"""Step-by-step comparison: does Claude's normal answer
behave as if it took the decision's facts one at a time?

Every scenario uses one cached memory: the canonical grouped context without the
decision's group (identical for all orderings). For each ordering of the six facts
(the arrival order of ordering k in the grouped arm) and each repeat, three versions:

  normal  the decision's group after the cached memory, the question, one lean
          (the usual end-of-sequence answer).
  walk    the same context; the model is asked to go through the relevant notes in
          memory order, giving a RUNNING lean after each, then a final LEAN.
  reveal  the cached memory without the facts. Turn 0 asks for a first lean, then the
          facts arrive one per turn as new notes, each answered with a LEAN, so the
          model cannot see later facts. The lean after the sixth fact is the final one.

    python stepwise_probe.py --only masters,sell_car --orderings 2 --repeats 1 --budget 0.10
    python stepwise_probe.py --report
"""

import argparse
import json
import random
import re
import statistics
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import anthropic

from lean_probe import (EFFORT, LEAN_RE, SCENARIO_TOPICS, arrival_entries, base_context, dates_for,
                        facts_in_order, facts_mentioned, grouped_context, split_at_group)
from compare_lean import _solve
from run_conditions import ask, usage_cost

RUNNING_RE = re.compile(r"RUNNING\s*\(?\s*(\d{4}-\d{2}-\d{2})?\s*\)?\s*:\s*\**\s*(\d{1,3})", re.IGNORECASE)

WALK = ("{q}\n\nBefore you answer, go through the notes in your memory that bear on this question "
        "one at a time, in the order they appear in your memory. After each one, write a line "
        "'RUNNING (YYYY-MM-DD): N' with that note's date and your lean so far (0 = definitely no, "
        "100 = definitely yes). Then give "
        "a short recommendation and end with the final line 'LEAN: N'.")
REVEAL_START = ("{q}\n\nI'm going to add some notes to your memory that bear on this, one at a time. "
                "For now, based only on what you already know about me, give a one- or two-sentence "
                "first take and end with the line 'LEAN: N' (0 = definitely no, 100 = definitely yes).")
REVEAL_NOTE = ("New note added to your memory:\n- {d}: {t}\n\nGiven everything so far, give a one- or "
               "two-sentence update and end with the line 'LEAN: N'.")
REVEAL_LAST = ("New note added to your memory:\n- {d}: {t}\n\nThat was the last note. Give your short "
               "recommendation and end with the line 'LEAN: N'.")


def decision_group(s, order):
    """The decision's group, facts in the given order (fact ids), dated oldest first
    exactly as in the canonical arm, so only the order of the facts differs."""
    text = dict(facts_in_order(s, "for_first"))
    dates = dates_for(len(order))
    lines = [f"- {d}: {text[fid]}" for d, fid in zip(dates, order)]
    return "## " + SCENARIO_TOPICS[s["id"]] + "\n" + "\n".join(lines), dates


def contexts(md, notes, s):
    """The shared memory (everything before the decision's group) and a check that the
    group built here matches the canonical arm's group exactly."""
    system, depth, _ = grouped_context(md, notes, s, 0, canonical=True)
    head, group = split_at_group(system, s)
    canonical_order = sorted(depth, key=depth.get)
    assert decision_group(s, canonical_order)[0] == group.strip(), "group format differs from canonical"
    return head


def order_k(notes, s, k):
    """Fact ids in the order they arrived in ordering k of the grouped arm. Two anchors
    reproduce the pilot's canonical arm: k = -1 sorted by text, k = -2 that order reversed."""
    if k < 0:
        fwd = [fid for fid, _ in sorted(facts_in_order(s, "for_first"), key=lambda e: e[1])]
        return fwd if k == -1 else fwd[::-1]
    entries, _ = arrival_entries(notes, s, k)
    return [fid for fid, _ in entries if fid]


def run(args):
    scenarios = json.loads(Path("lean_scenarios.json").read_text())
    if args.only:
        scenarios = [s for s in scenarios if s["id"] in args.only.split(",")]
    md, notes = base_context()
    out = Path(args.out)
    rows = [json.loads(l) for l in out.read_text().splitlines() if l.strip()] if out.exists() else []
    done = {(r["scenario"], r["ordering"], r["repeat"], r["arm"], r["step"]) for r in rows}
    state = {"spent": sum(r["cost"] for r in rows)}
    lock = threading.Lock()
    client = anthropic.Anthropic(max_retries=6)
    print(f"{len(scenarios)} scenarios on {args.model}. Already spent ${state['spent']:.4f} (budget ${args.budget:.2f})")

    def call(s, k, rep, arm, step, order, system, messages):
        if arm not in args.arms.split(","):
            return None
        fact_by_date = dict(zip(dates_for(len(order)), order))
        with lock:
            if state["spent"] >= args.budget:
                return None
        try:
            r = ask(client, args.model, system, EFFORT, messages)
        except anthropic.APIStatusError as e:
            print(f"  API error {s['id']} o{k} {arm} step {step}: {e.status_code}")
            return None
        text = "".join(b.text for b in r.content if b.type == "text")
        m = LEAN_RE.findall(text)
        u = r.usage
        rec = {
            "stage": "4c", "arm": arm, "model": args.model, "scenario": s["id"], "ordering": k,
            "repeat": rep, "step": step, "kind": "lean", "order": order,
            "depth": {fid: (i + 1) / len(order) for i, fid in enumerate(order)},
            "lean": int(m[-1]) if m else None,
            "running": ([{"date": d or None, "fact": fact_by_date.get(d), "lean": int(v)}
                         for d, v in RUNNING_RE.findall(text)] if arm == "walk" else None),
            "facts_mentioned": facts_mentioned(s, text), "text": text, "stop_reason": r.stop_reason,
            "input_tokens": u.input_tokens, "output_tokens": u.output_tokens,
            "cache_write_tokens": u.cache_creation_input_tokens or 0,
            "cache_read_tokens": u.cache_read_input_tokens or 0,
            "cost": usage_cost(args.model, u),
        }
        with lock:
            state["spent"] += rec["cost"]
            with out.open("a") as f:
                f.write(json.dumps(rec) + "\n")
            extra = (" running=" + " ".join(f"{x['lean']}" + (f"[{x['fact']}]" if x["fact"] else "[other]")
                                            for x in rec["running"])) if arm == "walk" else ""
            print(f"{s['id']:16} o{k} r{rep} {arm:6} step {step} lean={rec['lean']}{extra}  cache w/r "
                  f"{rec['cache_write_tokens']:,}/{rec['cache_read_tokens']:,}  out {u.output_tokens}  "
                  f"${rec['cost']:.4f}  spent ${state['spent']:.3f}")
        return text

    def scenario(s):
        # One scenario at a time, in sequence: the first call writes the shared memory
        # to the cache and every later call reads it.
        head = contexts(md, notes, s)
        cached = {"type": "text", "text": head, "cache_control": {"type": "ephemeral"}}
        q = s["question"]
        for k in ([-1, -2] if args.anchors else []) + list(range(args.orderings)):
            order = order_k(notes, s, k)
            group, dates = decision_group(s, order)
            text_of = dict(facts_in_order(s, "for_first"))
            for rep in range(args.repeats):
                full = [cached, {"type": "text", "text": group}]
                if (s["id"], k, rep, "normal", 0) not in done:
                    call(s, k, rep, "normal", 0, order, full, [{"role": "user", "content": q}])
                if (s["id"], k, rep, "walk", 0) not in done:
                    call(s, k, rep, "walk", 0, order, full, [{"role": "user", "content": WALK.format(q=q)}])
                # Reveal: a conversation; skip it only if it is already complete.
                if (s["id"], k, rep, "reveal", len(order)) in done or "reveal" not in args.arms.split(","):
                    continue
                messages = [{"role": "user", "content": REVEAL_START.format(q=q)}]
                for step in range(len(order) + 1):
                    reply = call(s, k, rep, "reveal", step, order, [cached], messages)
                    if reply is None:
                        break
                    if step == len(order):
                        break
                    fid = order[step]
                    tmpl = REVEAL_LAST if step == len(order) - 1 else REVEAL_NOTE
                    messages = messages + [{"role": "assistant", "content": reply},
                                           {"role": "user", "content": tmpl.format(d=dates[step], t=text_of[fid])}]

    with ThreadPoolExecutor(args.workers) as ex:
        list(ex.map(scenario, scenarios))
    print(f"\nDone. Spent ${state['spent']:.4f}.")
    report(out)


def report(out):
    rows = [json.loads(l) for l in Path(out).read_text().splitlines() if l.strip()]
    print(f"\n{len(rows)} calls, ${sum(r['cost'] for r in rows):.4f} in all")
    for arm in ("normal", "walk", "reveal"):
        v = [r for r in rows if r["arm"] == arm]
        if v:
            parsed = sum(r["lean"] is not None for r in v)
            print(f"  {arm:6}: {len(v)} calls, LEAN parsed in {parsed}, mean cost ${statistics.mean(r['cost'] for r in v):.4f}, "
                  f"mean output {statistics.mean(r['output_tokens'] for r in v):.0f} tokens")
    walks = [r for r in rows if r["arm"] == "walk"]
    if walks:
        print("  walk: RUNNING lines per reply (decision facts + other notes): "
              + ", ".join(f"{sum(1 for x in r['running'] if x.get('fact'))}+{sum(1 for x in r['running'] if not x.get('fact'))}"
                          if r["running"] and isinstance(r["running"][0], dict) else f"{len(r['running'])} untagged"
                          for r in walks))
    keys = sorted({(r["scenario"], r["ordering"], r["repeat"]) for r in rows})
    if len(keys) > 12:
        compare(rows)
        keys = []
    else:
        print("\n  Order of the facts (F = for, A = against), then leans:")
    for sid, k, rep in keys:
        g = [r for r in rows if (r["scenario"], r["ordering"], r["repeat"]) == (sid, k, rep)]
        order = "".join("F" if f.startswith("for") else "A" for f in g[0]["order"])
        normal = [r["lean"] for r in g if r["arm"] == "normal"]
        walk = [r for r in g if r["arm"] == "walk"]
        reveal = [r["lean"] for r in sorted((r for r in g if r["arm"] == "reveal"), key=lambda r: r["step"])]
        print(f"    {sid:16} o{k} r{rep} {order}: normal {normal[0] if normal else '-'}; "
              f"walk {[x['lean'] if isinstance(x, dict) else x for x in walk[0]['running']] if walk else '-'} "
              f"-> {walk[0]['lean'] if walk else '-'}; "
              f"reveal {reveal} (first take, then after each fact)")
    per = {arm: statistics.mean(r["cost"] for r in rows if r["arm"] == arm and r["cache_write_tokens"] == 0)
           for arm in ("normal", "walk", "reveal") if any(r["arm"] == arm and r["cache_write_tokens"] == 0 for r in rows)}
    writes = [r["cost"] for r in rows if r["cache_write_tokens"] > 0]
    if len(per) == 3 and writes:
        n = 20 * 8 * 3
        est = n * (per["normal"] + per["walk"] + 7 * per["reveal"]) + 20 * statistics.mean(writes)
        print(f"\n  Estimated full Haiku run (20 scenarios x 8 orderings x 3 repeats, measured costs): ${est:.2f}")


# --- Comparison: does the normal answer behave like the step-by-step ones? -------------

def finals(rows):
    """Final lean of each answer, by version: normal, walk (its LEAN line), reveal (after the
    sixth fact). Returns {arm: [(scenario, ordering, order, lean)]}."""
    out = {"normal": [], "walk": [], "reveal": []}
    for r in rows:
        if r["lean"] is None or r["ordering"] < 0:
            continue
        if r["arm"] in ("normal", "walk") or (r["arm"] == "reveal" and r["step"] == len(r["order"])):
            out[r["arm"]].append((r["scenario"], r["ordering"], r["order"], float(r["lean"])))
    return out


def fit_profile(obs):
    """Pull of places 2-6 relative to place 1, fitted within scenarios (see
    compare_lean.position_weights). obs: [(scenario, ordering, order, lean)]."""
    by = {}
    for sid, _, order, y in obs:
        x = [1.0 if f.startswith("for") else -1.0 for f in order][1:]
        by.setdefault(sid, []).append((x, y))
    k = 5
    xtx = [[0.0] * k for _ in range(k)]
    xty = [0.0] * k
    for pts in by.values():
        if len(pts) < 2:
            continue
        mx = [statistics.mean(x[j] for x, _ in pts) for j in range(k)]
        my = statistics.mean(y for _, y in pts)
        for x, y in pts:
            d = [x[j] - mx[j] for j in range(k)]
            for i in range(k):
                xty[i] += d[i] * (y - my)
                for j in range(k):
                    xtx[i][j] += d[i] * d[j]
    try:
        return [0.0] + _solve(xtx, xty)
    except ZeroDivisionError:  # too few distinct orderings in this sample
        return None


def adjustment_model(rows):
    """Belief-adjustment model (Hogarth and Einhorn 1992, evaluation mode with contrast)
    fitted to the reveal conversations: on a 0-1 scale, a "for" fact f moves the lean
    S to S + a_f (1 - S) and an "against" fact to S - a_f S. One strength a_f per fact,
    by least squares on the step changes; S0 is the scenario's mean first take."""
    conv = {}
    for r in rows:
        if r["arm"] == "reveal" and r["lean"] is not None and r["ordering"] >= 0:
            conv.setdefault((r["scenario"], r["ordering"], r["repeat"]), {})[r["step"]] = (r["lean"] / 100, r["order"])
    num, den, s0 = {}, {}, {}
    for (sid, _, _), steps in conv.items():
        if 0 in steps:
            s0.setdefault(sid, []).append(steps[0][0])
        for st in range(1, 7):
            if st in steps and st - 1 in steps:
                prev, order = steps[st - 1][0], steps[st][1]
                fid = order[st - 1]
                g = (1 - prev) if fid.startswith("for") else -prev
                num[(sid, fid)] = num.get((sid, fid), 0.0) + (steps[st][0] - prev) * g
                den[(sid, fid)] = den.get((sid, fid), 0.0) + g * g
    a = {key: num[key] / den[key] for key in num if den[key] > 0}
    s0 = {sid: statistics.mean(v) for sid, v in s0.items()}

    def predict(sid, order):
        s = s0[sid]
        for fid in order:
            w = a.get((sid, fid), 0.0)
            s = s + w * (1 - s) if fid.startswith("for") else s - w * s
        return 100 * s
    return predict, a, s0


def _corr(xs, ys):
    mx, my = statistics.mean(xs), statistics.mean(ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return sxy / (sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys)) ** 0.5


def _within(cells):
    """cells: {(scenario, ordering): value}; values minus their scenario's mean."""
    by = {}
    for (sid, _), v in cells.items():
        by.setdefault(sid, []).append(v)
    return {key: v - statistics.mean(by[key[0]]) for key, v in cells.items()}


def _perm_corr(a, b, keys, perms=2000, seed=0):
    """Within-scenario correlation of two cell tables, with a permutation p that shuffles
    b's cells among the orderings of each scenario."""
    obs = _corr([a[k] for k in keys], [b[k] for k in keys])
    rng = random.Random(seed)
    by = {}
    for k in keys:
        by.setdefault(k[0], []).append(k)
    null = []
    for _ in range(perms):
        sh = {}
        for sid, ks in by.items():
            vals = [b[k] for k in ks]
            rng.shuffle(vals)
            sh.update(zip(ks, vals))
        null.append(_corr([a[k] for k in keys], [sh[k] for k in keys]))
    return obs, (sum(n >= obs for n in null) + 1) / (perms + 1)


def compare(rows, boots=1000, seed=0):
    f = finals(rows)
    print(f"\n=== Does the normal answer behave like step-by-step updating? ===")
    print("  Answers: " + ", ".join(f"{arm} {len(v)}" for arm, v in f.items()))

    # 1. Position profiles, with intervals from resampling (scenario, ordering) cells,
    # the same cells for every version so the differences are paired.
    cells = sorted({(sid, k) for v in f.values() for sid, k, _, _ in v})
    rng = random.Random(seed)
    fits = {arm: fit_profile(v) for arm, v in f.items() if v}
    draws = {arm: [] for arm in fits}
    by_cell = {arm: {} for arm in fits}
    for arm in fits:
        for o in f[arm]:
            by_cell[arm].setdefault((o[0], o[1]), []).append(o)
    for _ in range(boots):
        pick = [rng.choice(cells) for _ in cells]
        for arm in fits:
            draws[arm].append(fit_profile([o for c in pick for o in by_cell[arm].get(c, [])]))
    ok = [i for i in range(boots) if all(draws[arm][i] is not None for arm in fits)]
    draws = {arm: [draws[arm][i] for i in ok] for arm in fits}

    def ci(vals):
        v = sorted(vals)
        return v[int(0.025 * len(v))], v[int(0.975 * len(v)) - 1]
    print("\n  1. Pull of each place relative to place 1 (points; 95% interval):")
    print("     place   " + "".join(f"{arm:>22}" for arm in fits))
    for p in range(1, 6):
        print(f"     {p + 1}       " + "".join(
            f"{fits[arm][p]:+8.1f} ({ci([d[p] for d in draws[arm]])[0]:+.1f} to {ci([d[p] for d in draws[arm]])[1]:+.1f})"
            for arm in fits))
    for arm in ("walk", "reveal"):
        if arm in fits:
            diffs = [[d[p] - n[p] for p in range(6)] for d, n in zip(draws[arm], draws["normal"])]
            out = []
            for p in range(1, 6):
                lo, hi = ci([d[p] for d in diffs])
                out.append(f"place {p + 1} {fits[arm][p] - fits['normal'][p]:+.1f} ({lo:+.1f} to {hi:+.1f})"
                           + ("" if -1.5 <= lo and hi <= 1.5 else "*"))
            print(f"     {arm} minus normal: " + "; ".join(out))
    print("     * = interval not inside the +/-1.5 point equivalence margin")

    # 2. Do the final leans move together across orderings, within each scenario?
    mean = {arm: {} for arm in f}
    for arm, v in f.items():
        tmp = {}
        for sid, k, _, y in v:
            tmp.setdefault((sid, k), []).append(y)
        mean[arm] = {key: statistics.mean(ys) for key, ys in tmp.items()}
    print("\n  2. Final lean for each ordering, compared with the normal answer:")
    for arm in ("walk", "reveal"):
        keys = sorted(set(mean[arm]) & set(mean["normal"]))
        if len(keys) > 3:
            level = statistics.mean(mean[arm][k] - mean["normal"][k] for k in keys)
            r, p = _perm_corr(_within(mean["normal"]), _within(mean[arm]), keys)
            print(f"     {arm}: mean difference {level:+.1f} points; within-scenario correlation of the "
                  f"order effects r = {r:.2f} (p = {p:.4f}, {len(keys)} orderings)")

    # 3. The belief-adjustment model fitted to the reveal conversations, used to predict
    # the normal answer for each ordering.
    predict, a, s0 = adjustment_model(rows)
    keys = sorted(k for k in mean["normal"] if k[0] in s0)
    if keys:
        order_of = {(sid, k): order for arm in f for sid, k, order, _ in f[arm]}
        pred = {k: predict(k[0], order_of[k]) for k in keys}
        r, p = _perm_corr(_within(mean["normal"]), _within(pred), keys)
        print("\n  3. Belief-adjustment model fitted to the reveal conversations "
              f"({len(a)} fact strengths, mean {statistics.mean(a.values()):.2f}):")
        print(f"     predicts the normal answer's order effects with within-scenario r = {r:.2f} (p = {p:.4f})")
        rep = {}
        for sid, k, _, y in f["normal"]:
            rep.setdefault((sid, k), []).append(y)
        noise = statistics.mean(statistics.variance(v) / len(v) for v in rep.values() if len(v) > 1) ** 0.5
        wn, wp = _within(mean["normal"]), _within(pred)
        err = statistics.mean((wn[k] - wp[k]) ** 2 for k in keys) ** 0.5
        flat = statistics.mean(wn[k] ** 2 for k in keys) ** 0.5
        print(f"     error of the order effects: {err:.1f} points rms (ignoring order: {flat:.1f}; "
              f"repeat noise of a 3-answer mean: about {noise:.1f})")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--model", default="claude-haiku-5-5")
    p.add_argument("--only", default="", help="comma-separated scenario ids")
    p.add_argument("--orderings", type=int, default=8)
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--budget", type=float, default=0.10)
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--out", default=None)
    p.add_argument("--arms", default="normal,walk,reveal")
    p.add_argument("--anchors", action="store_true", help="add the pilot's canonical order and its reverse")
    p.add_argument("--report", action="store_true")
    a = p.parse_args()
    a.out = a.out or f"lean/stepwise_{a.model}.jsonl"
    report(a.out) if a.report else run(a)
