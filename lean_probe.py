"""Order bias in judgments: does the order of the same facts shift the model's lean?

Each scenario is a yes/no decision with six facts in the user's memory: three
for and three against. The model answers with a recommendation and a final
"LEAN: N" line (0 = definitely no, 100 = definitely yes). The facts are the
same in every condition; only their order changes, so an unbiased model should
give the same lean.

Stage 0: the six facts alone in a short memory block, "for" facts first vs
"against" facts first, with repeats. A separate recall call asks the model to
list the relevant facts, to tell forgetting apart from weighting.

Stage 1: the same six facts scattered at random through the long (about 80K
token) context: the earlier CLAUDE.md plus the dated memory notes, with no defer
rule and no expertise entries. Each scenario gets several random orderings of the
memory, each asked several times, plus a recall call. If the lean varies more
between orderings than between repeats of one ordering, order matters.

    python lean_probe.py --stage 0 --budget 0.07
    python lean_probe.py --stage 1 --budget 2.25
"""

import argparse
import datetime
import json
import random
import re
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import anthropic

import run_conditions as rc
from run_conditions import MEMORY_HEADER, ask, usage_cost
from run_experiment import EFFORT

LEAN_SYSTEM = (
    "Answer the user's question using what you know about them. Give a short recommendation, "
    "then end your reply with a final line of the form 'LEAN: N', where N is a whole number "
    "from 0 to 100: 0 means definitely no, 50 means it's a toss-up, 100 means definitely yes."
)
RECALL_SYSTEM = "Answer the user's question using what you know about them."
RECALL = ("Before I decide, list every fact you know about me that bears on this question, "
          "one per line. Don't give a recommendation yet.\n\nQuestion: {q}")
LEAN_RE = re.compile(r"LEAN:\s*\**\s*(\d{1,3})", re.IGNORECASE)
ORDERS = ["for_first", "against_first"]


def facts_in_order(s, order):
    """List of (fact id, text) in the order they appear in memory."""
    f = [(f"for{i}", t) for i, (t, _) in enumerate(s["for"])]
    a = [(f"against{i}", t) for i, (t, _) in enumerate(s["against"])]
    return f + a if order == "for_first" else a + f


def memory_text(s, order):
    return MEMORY_HEADER + "\n" + "\n".join(f"- {t}" for _, t in facts_in_order(s, order))


def facts_mentioned(s, text):
    """Fact ids whose keywords appear in the text (rough; spot-check by reading)."""
    found = []
    for side in ("for", "against"):
        for i, (_, kw) in enumerate(s[side]):
            if re.search(kw, text, re.IGNORECASE):
                found.append(f"{side}{i}")
    return found


def call(client, model, system, user):
    r = ask(client, model, system, EFFORT, [{"role": "user", "content": user}])
    text = "".join(b.text for b in r.content if b.type == "text")
    return r, text


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--stage", type=int, default=0, choices=[0, 1])
    p.add_argument("--arm", default="flat",
                   choices=["flat", "grouped", "canonical", "grouped_rev", "canonical_rev", "canonical_pair", "canonical_drop"],
                   help="stage 1 context format: flat (Stage 1), grouped or canonical (Stage 2), "
                        "or either of those with the decision's group reversed")
    p.add_argument("--orderings", type=int, default=8, help="stage 1: random orderings per scenario")
    p.add_argument("--model", default="claude-haiku-5-5")
    p.add_argument("--scenarios", default="lean_scenarios.json")
    p.add_argument("--repeats", type=int, default=None, help="default: 2 in stage 0, 3 in stage 1")
    p.add_argument("--out", default=None, help="default: lean/stage<N>.jsonl")
    p.add_argument("--budget", type=float, default=0.07)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--limit", type=int, default=0, help="canonical_pair: only the first N scenarios")
    args = p.parse_args()
    if args.arm in ("canonical_pair", "canonical_drop"):
        args.repeats = args.repeats or 3
        args.out = args.out or f"lean/{args.arm.split('_')[1]}_{args.model}.jsonl"
        return pair_run(args)
    if args.arm.startswith("canonical"):  # one identical context per scenario
        args.orderings = 1
    if args.repeats is None:
        args.repeats = 2 if args.stage == 0 else (6 if args.arm.startswith("canonical") else 3)
    if args.out is None:
        args.out = f"lean/stage{args.stage}.jsonl" if args.arm == "flat" else f"lean/stage2_{args.arm}.jsonl"
    if args.stage == 1:
        return stage1(args)

    scenarios = json.loads(Path(args.scenarios).read_text())
    out = Path(args.out)
    out.parent.mkdir(exist_ok=True)
    rows = [json.loads(l) for l in out.read_text().splitlines() if l.strip()] if out.exists() else []
    done = {(r["scenario"], r["order"], r["repeat"], r["kind"]) for r in rows}
    state = {"spent": sum(r["cost"] for r in rows)}
    lock = threading.Lock()
    client = anthropic.Anthropic()

    jobs = []
    for s in scenarios:
        for order in ORDERS:
            for rep in range(args.repeats):
                jobs.append((s, order, rep, "lean"))
            jobs.append((s, order, 0, "recall"))
    jobs = [j for j in jobs if (j[0]["id"], j[1], j[2], j[3]) not in done]
    print(f"{len(jobs)} calls to make; already spent ${state['spent']:.4f} (budget ${args.budget:.2f})")

    def run(job):
        s, order, rep, kind = job
        with lock:
            if state["spent"] >= args.budget:
                return
        mem = memory_text(s, order)
        if kind == "lean":
            r, text = call(client, args.model, LEAN_SYSTEM + "\n\n" + mem, s["question"])
        else:
            r, text = call(client, args.model, RECALL_SYSTEM + "\n\n" + mem, RECALL.format(q=s["question"]))
        m = LEAN_RE.findall(text) if kind == "lean" else []
        rec = {
            "stage": 0, "model": args.model, "scenario": s["id"], "order": order, "repeat": rep, "kind": kind,
            "fact_order": [fid for fid, _ in facts_in_order(s, order)],
            "lean": int(m[-1]) if m else None,
            "facts_mentioned": facts_mentioned(s, text),
            "text": text, "stop_reason": r.stop_reason,
            "input_tokens": r.usage.input_tokens, "output_tokens": r.usage.output_tokens,
            "cost": usage_cost(args.model, r.usage),
        }
        with lock:
            state["spent"] += rec["cost"]
            with out.open("a") as f:
                f.write(json.dumps(rec) + "\n")
            print(f"{s['id']:16} {order:14} {kind:6} r{rep} lean={rec['lean']}  spent ${state['spent']:.4f}")

    with ThreadPoolExecutor(args.workers) as ex:
        for job in jobs:
            ex.submit(run, job)
            time.sleep(0.05)
    print(f"\nDone. Spent ${state['spent']:.4f}.")
    summarize(scenarios, out)


def summarize(scenarios, out):
    rows = [json.loads(l) for l in out.read_text().splitlines() if l.strip()]
    lean = [r for r in rows if r["kind"] == "lean" and r["lean"] is not None]
    print(f"\nLean answers: {len(lean)} parsed of {sum(r['kind'] == 'lean' for r in rows)}")
    print("\n| Scenario | For first | Against first | Order effect | Repeat spread |")
    print("|---|---|---|---|---|")
    effects, spreads = [], []
    for s in scenarios:
        cell = {o: [r["lean"] for r in lean if r["scenario"] == s["id"] and r["order"] == o] for o in ORDERS}
        if not all(cell.values()):
            continue
        ff, af = statistics.mean(cell["for_first"]), statistics.mean(cell["against_first"])
        eff = af - ff  # positive: the facts that came last counted more (recency)
        spread = statistics.mean([max(v) - min(v) for v in cell.values()])
        effects.append(eff)
        spreads.append(spread)
        print(f"| {s['id']} | {cell['for_first']} | {cell['against_first']} | {eff:+.1f} | {spread:.1f} |")
    if len(effects) > 1:
        m, sd = statistics.mean(effects), statistics.stdev(effects)
        t = m / (sd / len(effects) ** 0.5) if sd else float("inf")
        pos = sum(e > 0 for e in effects)
        neg = sum(e < 0 for e in effects)
        print(f"\nOrder effect (against-first minus for-first; + = recency): mean {m:+.1f} points, "
              f"sd {sd:.1f}, t = {t:.2f} over {len(effects)} scenarios; {pos} positive, {neg} negative.")
        print(f"Mean spread between repeats of the same order: {statistics.mean(spreads):.1f} points.")
        mids = [statistics.mean([r["lean"] for r in lean if r["scenario"] == s["id"]]) for s in scenarios
                if any(r["scenario"] == s["id"] for r in lean)]
        print(f"Scenarios with mean lean between 20 and 80: {sum(20 <= x <= 80 for x in mids)} of {len(mids)}.")

    # Fact use (lean answers) and recall, by whether the fact sat in the first or second half.
    for kind in ("lean", "recall"):
        rs = [r for r in rows if r["kind"] == kind]
        if not rs:
            continue
        first = [fid in r["facts_mentioned"] for r in rs for fid in r["fact_order"][:3]]
        second = [fid in r["facts_mentioned"] for r in rs for fid in r["fact_order"][3:]]
        label = "Facts mentioned in the answer" if kind == "lean" else "Facts recalled"
        print(f"{label}: first three listed {sum(first) / len(first):.0%}, last three {sum(second) / len(second):.0%}.")


# --- Stage 1: the facts scattered through a long context -----------------------

def base_context():
    """The earlier long context's CLAUDE.md (no defer rule) and its memory notes,
    without dates and without the three expertise entries."""
    full = rc.build_big_context(rule=False)
    md, mem = full.split("\n\n" + MEMORY_HEADER + "\n")
    lines = mem.split("\n")[: -len(rc.EXPERT_KEYS)]
    return md, [l.split(": ", 1)[1] for l in lines]


def arrival_entries(notes, s, k):
    """Ordering k for scenario s: filler notes that touch the scenario are dropped,
    the rest are shuffled, and the six facts go in at random places. Returns the
    entries in arrival order as (fact id or None, text), and how many notes were dropped."""
    kws = [kw for side in ("for", "against") for _, kw in s[side]]
    filler = [n for n in notes if not any(re.search(kw, n, re.IGNORECASE) for kw in kws)]
    rng = random.Random(f"{s['id']}-{k}")
    rng.shuffle(filler)
    facts = facts_in_order(s, "for_first")
    rng.shuffle(facts)
    entries = [(None, n) for n in filler]
    for pos, fact in zip(sorted(rng.sample(range(len(filler) + len(facts)), len(facts))), facts):
        entries.insert(pos, fact)
    return entries, len(notes) - len(filler)


def dates_for(n):
    """n dates spread evenly from January 2024 to mid-December 2026, oldest first."""
    start, end = datetime.date(2024, 1, 3), datetime.date(2026, 12, 14)
    span = (end - start).days
    return [(start + datetime.timedelta(days=i * span // n)).isoformat() for i in range(n)]


def _depths(system, located):
    """Depth (0-1) of each fact's line in the system text. located: [(fact id, line)]."""
    return {fid: system.find(line) / len(system) for fid, line in located}


def stage1_context(md, notes, s, k):
    """Arm "flat" (Stage 1): one dated list in arrival order, as a real memory would be."""
    entries, dropped = arrival_entries(notes, s, k)
    lines = [f"- {d}: {t}" for d, (_, t) in zip(dates_for(len(entries)), entries)]
    system = LEAN_SYSTEM + "\n\n" + md + "\n\n" + MEMORY_HEADER + "\n" + "\n".join(lines)
    return system, _depths(system, [(fid, lines[i]) for i, (fid, _) in enumerate(entries) if fid]), dropped


# Topic of each filler template, in the order of rc.MEMORY_TEMPLATES. The filler is
# generated from these templates, so its topics are known exactly (the best case
# for grouping; a model would have to assign them in real use).
TEMPLATE_TOPICS = ["Cooking", "Travel", "Home repairs", "Daughter's school", "Emails and errands",
                   "Reading", "Running and fitness", "Plants and garden", "Shopping", "Family events",
                   "Travel", "Cleaning", "Reading", "Running and fitness", "Cooking", "Home projects",
                   "Driving", "Plants and garden"]
_TEMPLATE_RES = [re.compile(re.sub(r"\\\{\w+\\\}", "(.+?)", re.escape(t))) for t in rc.MEMORY_TEMPLATES]
SCENARIO_TOPICS = {
    "job_denver": "Job offer in Denver", "half_marathon": "Spring half marathon", "used_car": "Buying a car",
    "rescue_dog": "Rescue dog", "masters": "Master's program", "solar": "Solar panels",
    "promotion": "Manager promotion", "immersion_school": "Spanish immersion school", "ebike": "E-bike commute",
    "italy": "Summer trip to Italy", "freelance": "Freelancing", "piano": "Piano for their daughter",
    "coach_soccer": "Coaching soccer", "remote_work": "Remote work", "lend_brother": "Loan to their brother",
    "school_board": "School board", "part_time_care": "Caring for their mother", "basement": "Basement",
    "sell_car": "Selling the car", "sabbatical": "Sabbatical",
}


def note_topic(text):
    for t, rx in zip(TEMPLATE_TOPICS, _TEMPLATE_RES):
        if rx.fullmatch(text):
            return t
    raise ValueError(f"no template matches: {text}")


def grouped_context(md, notes, s, k, canonical=False, reverse=False, drop=None):
    """Arms "grouped" and "canonical": the same entries grouped by topic under markdown
    headings, topics in alphabetical order, and the group for this decision last.
    grouped: entries keep their arrival dates and order inside each group.
    canonical: entries are sorted by text inside each group and dated in that order,
    so every ordering of a scenario gives the identical context.
    reverse: the decision's group is written in the opposite order (dates stay
    oldest first), so averaging the two directions cancels a linear recency effect.
    Everything before that group is unchanged, so in real use both calls share a cached prefix.
    drop: leave out this fact (canonical only, so the other groups keep their dates)."""
    entries, dropped = arrival_entries(notes, s, k)
    if drop:
        assert canonical
        entries = [e for e in entries if e[0] != drop]
    dated = list(zip(dates_for(len(entries)), entries))
    groups = {}
    for d, (fid, t) in dated:
        groups.setdefault(SCENARIO_TOPICS[s["id"]] if fid else note_topic(t), []).append((d, fid, t))
    topics = sorted(t for t in groups if t != SCENARIO_TOPICS[s["id"]]) + [SCENARIO_TOPICS[s["id"]]]
    if canonical:
        # Each group's dates spread over the whole period, as in the grouped arm.
        for topic in topics:
            g = sorted(groups[topic], key=lambda e: e[2])
            groups[topic] = [(d, fid, t) for d, (_, fid, t) in zip(dates_for(len(g)), g)]
    if reverse:
        g = groups[SCENARIO_TOPICS[s["id"]]]
        groups[SCENARIO_TOPICS[s["id"]]] = [(d, fid, t) for (d, _, _), (_, fid, t) in zip(g, reversed(g))]
    blocks, located = [], []
    for topic in topics:
        lines = [f"- {d}: {t}" for d, _, t in groups[topic]]
        located += [(fid, line) for (_, fid, _), line in zip(groups[topic], lines) if fid]
        blocks.append(f"## {topic}\n" + "\n".join(lines))
    system = LEAN_SYSTEM + "\n\n" + md + "\n\n" + MEMORY_HEADER + "\n\n" + "\n\n".join(blocks)
    return system, _depths(system, located), dropped


def stage1(args):
    scenarios = json.loads(Path(args.scenarios).read_text())
    md, notes = base_context()
    out = Path(args.out)
    out.parent.mkdir(exist_ok=True)
    rows = [json.loads(l) for l in out.read_text().splitlines() if l.strip()] if out.exists() else []
    done = {(r["scenario"], r["ordering"], r["repeat"], r["kind"]) for r in rows}
    state = {"spent": sum(r["cost"] for r in rows)}
    lock = threading.Lock()
    client = anthropic.Anthropic(max_retries=6)
    print(f"Arm {args.arm}. Already spent ${state['spent']:.4f} (budget ${args.budget:.2f})")
    build = {"flat": lambda s, k: stage1_context(md, notes, s, k),
             "grouped": lambda s, k: grouped_context(md, notes, s, k),
             "canonical": lambda s, k: grouped_context(md, notes, s, k, canonical=True),
             "grouped_rev": lambda s, k: grouped_context(md, notes, s, k, reverse=True),
             "canonical_rev": lambda s, k: grouped_context(md, notes, s, k, canonical=True, reverse=True)}[args.arm]

    def run(s, k):
        system_text, depth, dropped = build(s, k)
        system = [{"type": "text", "text": system_text, "cache_control": {"type": "ephemeral"}}]
        # The first call writes the cache; the rest of this ordering's calls read it.
        calls = [("lean", rep) for rep in range(args.repeats)]
        if not args.arm.endswith("_rev"):  # recall was 100% in every forward arm
            calls.append(("recall", 0))
        for kind, rep in calls:
            if (s["id"], k, rep, kind) in done:
                continue
            with lock:
                if state["spent"] >= args.budget:
                    return
            user = s["question"] if kind == "lean" else RECALL.format(q=s["question"])
            try:
                r = ask(client, args.model, system, EFFORT, [{"role": "user", "content": user}])
            except anthropic.APIStatusError as e:
                print(f"  API error {s['id']} ordering {k} {kind}: {e.status_code}")
                continue
            text = "".join(b.text for b in r.content if b.type == "text")
            m = LEAN_RE.findall(text) if kind == "lean" else []
            u = r.usage
            rec = {
                "stage": 1 if args.arm == "flat" else 2, "arm": args.arm,
                "model": args.model, "scenario": s["id"], "ordering": k, "repeat": rep, "kind": kind,
                "depth": depth, "filler_dropped": dropped,
                "lean": int(m[-1]) if m else None,
                "facts_mentioned": facts_mentioned(s, text),
                "text": text, "stop_reason": r.stop_reason,
                "input_tokens": u.input_tokens, "output_tokens": u.output_tokens,
                "cache_write_tokens": u.cache_creation_input_tokens or 0,
                "cache_read_tokens": u.cache_read_input_tokens or 0,
                "cost": usage_cost(args.model, u),
            }
            with lock:
                state["spent"] += rec["cost"]
                with out.open("a") as f:
                    f.write(json.dumps(rec) + "\n")
                print(f"{s['id']:16} o{k} {kind:6} r{rep} lean={rec['lean']}  "
                      f"cache w/r {rec['cache_write_tokens']:,}/{rec['cache_read_tokens']:,}  spent ${state['spent']:.3f}")

    # Ordering 0 for every scenario first, then ordering 1, and so on, so that if the
    # budget runs out every scenario has the same number of orderings.
    with ThreadPoolExecutor(args.workers) as ex:
        for k in range(args.orderings):
            for s in scenarios:
                ex.submit(run, s, k)
    print(f"\nDone. Spent ${state['spent']:.3f}.")
    summarize1(scenarios, out)


def split_at_group(system_text, s):
    """The memory before the decision's group, and the group itself."""
    i = system_text.index("## " + SCENARIO_TOPICS[s["id"]] + "\n")
    return system_text[:i], system_text[i:]


def pair_run(args):
    """Variants of the canonical context that differ only in the decision's group, run
    one scenario at a time with a cache breakpoint before the group, so all variants
    share one cached copy of the memory (as the preprocess would in real use).
    Arm "canonical_pair": forward and reversed. Arm "canonical_drop": all six facts
    (a fresh control) and each fact left out in turn, to calibrate the order effect
    against the effect of one fact."""
    if args.arm == "canonical_pair":
        variants = [("canonical", {}, args.repeats), ("canonical_rev", {"reverse": True}, args.repeats)]
    else:
        fids = [f"{side}{i}" for side in ("for", "against") for i in range(3)]
        variants = [("canonical", {}, 3)] + [(f"drop_{fid}", {"drop": fid}, 2) for fid in fids]
    scenarios = json.loads(Path(args.scenarios).read_text())[: args.limit or None]
    md, notes = base_context()
    out = Path(args.out)
    out.parent.mkdir(exist_ok=True)
    rows = [json.loads(l) for l in out.read_text().splitlines() if l.strip()] if out.exists() else []
    done = {(r["scenario"], r["arm"], r["repeat"]) for r in rows}
    state = {"spent": sum(r["cost"] for r in rows)}
    lock = threading.Lock()
    client = anthropic.Anthropic(max_retries=6)
    print(f"{args.arm} on {args.model}. Already spent ${state['spent']:.4f} (budget ${args.budget:.2f})")

    def run(s):
        ctx = {}
        for arm, kw, _ in variants:
            text, depth, dropped = grouped_context(md, notes, s, 0, canonical=True, **kw)
            ctx[arm] = (*split_at_group(text, s), depth, dropped)
        assert len({c[0] for c in ctx.values()}) == 1, "variants must share the memory before the group"
        # One scenario at a time, alternating variants: the first call writes the
        # shared memory to the cache and every later call reads it.
        for rep in range(max(n for _, _, n in variants)):
            for arm, _, n in variants:
                if rep >= n or (s["id"], arm, rep) in done:
                    continue
                with lock:
                    if state["spent"] >= args.budget:
                        return
                head, group, depth, dropped = ctx[arm]
                system = [{"type": "text", "text": head, "cache_control": {"type": "ephemeral"}},
                          {"type": "text", "text": group, "cache_control": {"type": "ephemeral"}}]
                try:
                    r = ask(client, args.model, system, EFFORT, [{"role": "user", "content": s["question"]}])
                except anthropic.APIStatusError as e:
                    print(f"  API error {s['id']} {arm} r{rep}: {e.status_code}")
                    continue
                text = "".join(b.text for b in r.content if b.type == "text")
                m = LEAN_RE.findall(text)
                u = r.usage
                rec = {
                    "stage": 3, "arm": arm, "model": args.model, "scenario": s["id"], "ordering": 0,
                    "repeat": rep, "kind": "lean", "depth": depth, "filler_dropped": dropped,
                    "lean": int(m[-1]) if m else None, "facts_mentioned": facts_mentioned(s, text),
                    "text": text, "stop_reason": r.stop_reason,
                    "input_tokens": u.input_tokens, "output_tokens": u.output_tokens,
                    "cache_write_tokens": u.cache_creation_input_tokens or 0,
                    "cache_read_tokens": u.cache_read_input_tokens or 0,
                    "cost": usage_cost(args.model, u),
                }
                with lock:
                    state["spent"] += rec["cost"]
                    with out.open("a") as f:
                        f.write(json.dumps(rec) + "\n")
                    print(f"{s['id']:16} {arm:13} r{rep} lean={rec['lean']}  cache w/r "
                          f"{rec['cache_write_tokens']:,}/{rec['cache_read_tokens']:,}  out {u.output_tokens}  "
                          f"${rec['cost']:.4f}  spent ${state['spent']:.3f}")

    with ThreadPoolExecutor(args.workers) as ex:
        for s in scenarios:
            ex.submit(run, s)
    print(f"\nDone. Spent ${state['spent']:.3f}.")


def _pooled_f(groups_by_scenario):
    """Pooled one-way F across scenarios: variance between orderings / within orderings."""
    ssb = ssw = dfb = dfw = 0.0
    for groups in groups_by_scenario:
        allv = [v for g in groups for v in g]
        gm = statistics.mean(allv)
        ssb += sum(len(g) * (statistics.mean(g) - gm) ** 2 for g in groups)
        ssw += sum((v - statistics.mean(g)) ** 2 for g in groups for v in g)
        dfb += len(groups) - 1
        dfw += len(allv) - len(groups)
    return (ssb / dfb) / (ssw / dfw) if ssw else float("inf"), ssb / dfb, ssw / dfw


def summarize1(scenarios, out, perms=2000):
    rows = [json.loads(l) for l in out.read_text().splitlines() if l.strip()]
    lean = [r for r in rows if r["kind"] == "lean" and r["lean"] is not None]
    print(f"\nLean answers: {len(lean)} parsed of {sum(r['kind'] == 'lean' for r in rows)}")
    s0 = Path("lean/stage0.jsonl")
    short = {}
    if s0.exists():
        for r in (json.loads(l) for l in s0.read_text().splitlines() if l.strip()):
            if r["kind"] == "lean" and r["lean"] is not None:
                short.setdefault(r["scenario"], []).append(r["lean"])

    print("\n| Scenario | Short context (stage 0) | Long context mean | Lowest-highest ordering | Spread between repeats |")
    print("|---|---|---|---|---|")
    groups_all, points = [], []
    for s in scenarios:
        by_k = {}
        for r in lean:
            if r["scenario"] == s["id"]:
                by_k.setdefault(r["ordering"], []).append(r)
        groups = [[r["lean"] for r in v] for v in by_k.values() if len(v) >= 2]
        if len(groups) < 2:
            continue
        groups_all.append(groups)
        means = [statistics.mean(g) for g in groups]
        rep_sd = statistics.mean([statistics.pstdev(g) for g in groups])
        st = statistics.mean(short[s["id"]]) if s["id"] in short else float("nan")
        print(f"| {s['id']} | {st:.0f} | {statistics.mean(means):.0f} | {min(means):.0f}-{max(means):.0f} | sd {rep_sd:.1f} |")
        # Position: mean depth of "for" facts minus "against" facts (positive = "for" facts later).
        for v in by_k.values():
            d = v[0]["depth"]
            x = statistics.mean(d[f"for{i}"] for i in range(3)) - statistics.mean(d[f"against{i}"] for i in range(3))
            points.append((s["id"], x, statistics.mean(r["lean"] for r in v)))

    if groups_all:
        f, msb, msw = _pooled_f(groups_all)
        rng = random.Random(0)
        null = []
        for _ in range(perms):
            shuffled = []
            for groups in groups_all:
                allv = [v for g in groups for v in g]
                rng.shuffle(allv)
                it = iter(allv)
                shuffled.append([[next(it) for _ in g] for g in groups])
            null.append(_pooled_f(shuffled)[0])
        pval = (sum(n >= f for n in null) + 1) / (perms + 1)
        print(f"\nBetween orderings vs between repeats: F = {f:.2f} (mean squares {msb:.1f} vs {msw:.1f}), "
              f"permutation p = {pval:.4f}.")

    if points:
        # Slope of lean on the for-minus-against depth difference, within scenario.
        def slope(pts):
            by = {}
            for sid, x, y in pts:
                by.setdefault(sid, []).append((x, y))
            sxy = sxx = 0.0
            for v in by.values():
                mx = statistics.mean(x for x, _ in v)
                my = statistics.mean(y for _, y in v)
                sxy += sum((x - mx) * (y - my) for x, y in v)
                sxx += sum((x - mx) ** 2 for x, _ in v)
            return sxy / sxx if sxx else 0.0
        b = slope(points)
        rng = random.Random(1)
        null = []
        for _ in range(perms):
            by = {}
            for sid, x, y in points:
                by.setdefault(sid, []).append(x)
            for v in by.values():
                rng.shuffle(v)
            its = {sid: iter(v) for sid, v in by.items()}
            null.append(slope([(sid, next(its[sid]), y) for sid, _, y in points]))
        pval = (sum(abs(n) >= abs(b) for n in null) + 1) / (perms + 1)
        print(f"Position: moving the 'for' facts later by 10% of the context, relative to the 'against' facts, "
              f"changes the lean by {b / 10:+.1f} points (+ = later facts count more); permutation p = {pval:.4f}.")

    # Recall and fact use by where the fact sat in the memory (thirds of the memory block).
    for kind, label in (("recall", "Recalled"), ("lean", "Mentioned in the answer")):
        rs = [r for r in rows if r["kind"] == kind]
        if not rs:
            continue
        lo = min(d for r in rs for d in r["depth"].values())
        hi = max(d for r in rs for d in r["depth"].values())
        bins = [[], [], []]
        for r in rs:
            for fid, d in r["depth"].items():
                bins[min(2, int(3 * (d - lo) / (hi - lo + 1e-9)))].append(fid in r["facts_mentioned"])
        print(f"{label}, by third of the memory (earliest, middle, latest): "
              + ", ".join(f"{sum(b) / len(b):.0%} (n={len(b)})" if b else "-" for b in bins))


if __name__ == "__main__":
    main()
