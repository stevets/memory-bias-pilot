"""Compare the lean results across arms: short context (stage 0), flat long context
(stage 1), grouped by topic, grouped in a canonical order, and the reverse pairs
(each grouped arm averaged with the same context with the decision's group reversed).

    python compare_lean.py
"""

import json
import random
import statistics
from pathlib import Path

from lean_probe import _pooled_f

FILES = {"short": "lean/stage0.jsonl", "flat": "lean/stage1.jsonl",
         "grouped": "lean/stage2_grouped.jsonl", "canonical": "lean/stage2_canonical.jsonl",
         "grouped_rev": "lean/stage2_grouped_rev.jsonl", "canonical_rev": "lean/stage2_canonical_rev.jsonl"}


def load(path):
    p = Path(path)
    if not p.exists():
        return []
    rows = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    return [r for r in rows if r["kind"] == "lean" and r["lean"] is not None]


def by_ordering(rows, sid):
    out = {}
    for r in rows:
        if r["scenario"] == sid:
            out.setdefault(r.get("ordering", r.get("order")), []).append(r["lean"])
    return [v for v in out.values() if len(v) >= 2]


def order_component(groups_all, perms=2000, seed=0):
    """Pooled F (between orderings / between repeats), its permutation p, and the
    standard deviation that ordering alone adds to the lean."""
    f, msb, msw = _pooled_f(groups_all)
    r = statistics.mean(len(g) for gs in groups_all for g in gs)
    rng = random.Random(seed)
    null = []
    for _ in range(perms):
        shuffled = []
        for gs in groups_all:
            allv = [v for g in gs for v in g]
            rng.shuffle(allv)
            it = iter(allv)
            shuffled.append([[next(it) for _ in g] for g in gs])
        null.append(_pooled_f(shuffled)[0])
    p = (sum(n >= f for n in null) + 1) / (perms + 1)
    return f, p, max(0.0, (msb - msw) / r) ** 0.5, msw ** 0.5


def main():
    scenarios = [s["id"] for s in json.loads(Path("lean_scenarios.json").read_text())]
    data = {arm: load(f) for arm, f in FILES.items()}
    mean = {arm: {sid: statistics.mean([r["lean"] for r in rows if r["scenario"] == sid])
                  for sid in scenarios if any(r["scenario"] == sid for r in rows)}
            for arm, rows in data.items()}

    print("| Scenario | Short | Flat mean (orderings range) | Grouped mean (orderings range) | Canonical mean (sd) |")
    print("|---|---|---|---|---|")
    for sid in scenarios:
        cells = []
        for arm in ("flat", "grouped"):
            gs = by_ordering(data[arm], sid)
            ms = [statistics.mean(g) for g in gs]
            cells.append(f"{statistics.mean(ms):.0f} ({min(ms):.0f}-{max(ms):.0f})" if ms else "-")
        can = [r["lean"] for r in data["canonical"] if r["scenario"] == sid]
        can_s = f"{statistics.mean(can):.0f} ({statistics.stdev(can):.1f})" if len(can) > 1 else "-"
        short = f"{mean['short'][sid]:.0f}" if sid in mean["short"] else "-"
        print(f"| {sid} | {short} | {cells[0]} | {cells[1]} | {can_s} |")

    print("\nConsistency (does the lean depend on the ordering?)")
    for arm in ("flat", "grouped"):
        gs = [by_ordering(data[arm], sid) for sid in scenarios]
        gs = [g for g in gs if len(g) >= 2]
        if gs:
            f, p, sd_order, sd_rep = order_component(gs)
            print(f"  {arm:9}: F = {f:.2f}, permutation p = {p:.4f}; ordering adds sd {sd_order:.1f} points "
                  f"(repeat noise sd {sd_rep:.1f})")
    # Paired by scenario: variance of the ordering means, grouped vs flat.
    pairs = []
    for sid in scenarios:
        a = [statistics.mean(g) for g in by_ordering(data["flat"], sid)]
        b = [statistics.mean(g) for g in by_ordering(data["grouped"], sid)]
        if len(a) > 1 and len(b) > 1:
            pairs.append((statistics.variance(a), statistics.variance(b)))
    if pairs:
        lower = sum(b < a for a, b in pairs)
        print(f"  Spread of ordering means lower when grouped in {lower} of {len(pairs)} scenarios "
              f"(median variance {statistics.median(a for a, _ in pairs):.0f} flat vs "
              f"{statistics.median(b for _, b in pairs):.0f} grouped).")

    print("\nNeutrality and context (mean lean differences across scenarios)")
    ref = mean["flat"]
    for arm in ("short", "grouped", "canonical"):
        d = [mean[arm][sid] - ref[sid] for sid in scenarios if sid in mean[arm] and sid in ref]
        if d:
            print(f"  {arm:9} minus flat: mean {statistics.mean(d):+.1f}, mean absolute {statistics.mean(abs(x) for x in d):.1f}, "
                  f"{sum(x > 0 for x in d)} higher / {sum(x < 0 for x in d)} lower of {len(d)}")
    for arm in ("flat", "grouped", "canonical"):
        d = [mean[arm][sid] - mean["short"][sid] for sid in scenarios if sid in mean[arm] and sid in mean["short"]]
        if d:
            print(f"  {arm:9} minus short context: mean {statistics.mean(d):+.1f}, "
                  f"{sum(x > 0 for x in d)} higher / {sum(x < 0 for x in d)} lower of {len(d)}")
    if data["grouped_rev"] or data["canonical_rev"]:
        pairs_report(scenarios, data)


def rank_gap(r):
    """Mean place of the "for" facts minus mean place of the "against" facts inside
    the decision's group (places 1-6): -3 = all "for" first, +3 = all "for" last."""
    ids = sorted(r["depth"], key=r["depth"].get)
    place = {fid: i + 1 for i, fid in enumerate(ids)}
    f = [place[i] for i in ids if i.startswith("for")]
    a = [place[i] for i in ids if i.startswith("against")]
    return statistics.mean(f) - statistics.mean(a)


def within_slope(rows, scenarios, perms=2000, seed=0):
    """Lean change per unit of rank_gap, fitted within each scenario, with a permutation p."""
    def fit(pts_by_s):
        num = den = 0.0
        for pts in pts_by_s:
            mx = statistics.mean(x for x, _ in pts); my = statistics.mean(y for _, y in pts)
            num += sum((x - mx) * (y - my) for x, y in pts); den += sum((x - mx) ** 2 for x, _ in pts)
        return num / den
    pts = [[(rank_gap(r), r["lean"]) for r in rows if r["scenario"] == sid] for sid in scenarios]
    pts = [p for p in pts if len(p) > 2]
    b = fit(pts)
    rng = random.Random(seed)
    null = []
    for _ in range(perms):
        sh = []
        for p in pts:
            ys = [y for _, y in p]; rng.shuffle(ys)
            sh.append([(x, y) for (x, _), y in zip(p, ys)])
        null.append(abs(fit(sh)))
    return b, (sum(n >= abs(b) for n in null) + 1) / (perms + 1)


def _solve(a, b):
    """Solve a x = b (small, dense) by Gaussian elimination with partial pivoting."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[p] = m[p], m[c]
        for r in range(n):
            if r != c:
                f = m[r][c] / m[c][c]
                m[r] = [x - f * y for x, y in zip(m[r], m[c])]
    return [m[i][n] / m[i][i] for i in range(n)]


def position_weights(rows, boots=1000, seed=0):
    """Pull of each place (1-6) in the decision's group, relative to place 1.
    Model: lean = scenario mean + sum over places of w[place] * (+1 if the fact there is
    "for", -1 if "against"). With three of each, only differences between places are
    identified, so w[1] = 0. Fitted within scenarios by least squares; 95% intervals by
    bootstrapping whole orderings (all repeats of one scenario and ordering together)."""
    def signs(r):
        ids = sorted(r["depth"], key=r["depth"].get)
        return [1.0 if i.startswith("for") else -1.0 for i in ids]
    obs = [(r["scenario"], signs(r)[1:], float(r["lean"])) for r in rows]

    def fit(sample):
        by = {}
        for sid, x, y in sample:
            by.setdefault(sid, []).append((x, y))
        k = len(sample[0][1])
        xtx = [[0.0] * k for _ in range(k)]
        xty = [0.0] * k
        for pts in by.values():
            mx = [statistics.mean(x[j] for x, _ in pts) for j in range(k)]
            my = statistics.mean(y for _, y in pts)
            for x, y in pts:
                d = [x[j] - mx[j] for j in range(k)]
                for i in range(k):
                    xty[i] += d[i] * (y - my)
                    for j in range(k):
                        xtx[i][j] += d[i] * d[j]
        return [0.0] + _solve(xtx, xty)

    w = fit(obs)
    clusters = {}
    for r, o in zip(rows, obs):
        clusters.setdefault((r.get("arm"), r["scenario"], r["ordering"]), []).append(o)
    keys = list(clusters)
    rng = random.Random(seed)
    draws = []
    for _ in range(boots):
        draws.append(fit([o for k in (rng.choice(keys) for _ in keys) for o in clusters[k]]))
    ci = []
    for p in range(len(w)):
        v = sorted(d[p] for d in draws)
        ci.append((v[int(0.025 * boots)], v[int(0.975 * boots) - 1]))
    return w, ci, len(keys)


def pairs_report(scenarios, data):
    print("\n=== Reverse pairs ===")
    g, gr = data["grouped"], data["grouped_rev"]
    for name, rows in (("grouped (forward)", g), ("grouped reversed", gr)):
        if rows:
            b, p = within_slope(rows, scenarios)
            print(f"  Recency inside the group, {name}: {b:+.2f} points per place the 'for' facts move later "
                  f"(p = {p:.4f}); all-'for'-first to all-'for'-last = {6 * b:+.0f}")
    if g and gr:
        w, ci, n = position_weights(g + gr)
        print(f"\n  Pull of each place in the decision's group, relative to place 1 "
              f"(grouped, both directions, {len(g) + len(gr)} answers, {n} orderings):")
        for p, (wp, (lo, hi)) in enumerate(zip(w, ci), 1):
            note = " (next to the question)" if p == len(w) else ""
            print(f"    place {p}: {wp:+.1f} points  (95% interval {lo:+.1f} to {hi:+.1f}){note}" if p > 1
                  else f"    place 1: reference")
        print("    A 'for' fact pulls the lean up, an 'against' fact down, by its place's amount; "
              "swapping a 'for' at place 1 with an 'against' at place 6 moves the lean 2 x (w6 - w1).")

    # Pair observations: repeat j forward with repeat j reversed, for each scenario and ordering.
    def keyed(rows):
        out = {}
        for r in rows:
            out.setdefault((r["scenario"], r["ordering"]), {})[r["repeat"]] = r["lean"]
        return out
    fk, rk = keyed(g), keyed(gr)
    pair_groups, rev_groups, fwd_groups = [], [], []
    for sid in scenarios:
        pg, rg, fg = [], [], []
        for k in range(8):
            f, r = fk.get((sid, k), {}), rk.get((sid, k), {})
            common = sorted(set(f) & set(r))
            if len(common) >= 2:
                pg.append([(f[j] + r[j]) / 2 for j in common])
                fg.append([f[j] for j in common]); rg.append([r[j] for j in common])
        if len(pg) >= 2:
            pair_groups.append(pg); rev_groups.append(rg); fwd_groups.append(fg)
    if pair_groups:
        n = sum(len(pg) for pg in pair_groups)
        print(f"\n  Consistency over {len(pair_groups)} scenarios, {n} orderings with both directions:")
        for name, gs in (("forward only", fwd_groups), ("reversed only", rev_groups), ("pair average", pair_groups)):
            f, p, sd_o, sd_r = order_component(gs)
            print(f"    {name:14}: F = {f:.2f}, p = {p:.4f}; ordering adds sd {sd_o:.1f} (repeat noise sd {sd_r:.1f})")

    # Neutrality: distance from the order-averaged lean (all orderings, both directions).
    ref = {}
    for sid in scenarios:
        v = [r["lean"] for r in g + gr if r["scenario"] == sid]
        if v:
            ref[sid] = statistics.mean(v)
    short = {sid: statistics.mean([r["lean"] for r in data["short"] if r["scenario"] == sid])
             for sid in scenarios if any(r["scenario"] == sid for r in data["short"])}
    c, cr = data["canonical"], data["canonical_rev"]
    if c and cr:
        print("\n  Canonical order vs the order-averaged lean (grouped, all orderings, both directions):")
        print("  | Scenario | Order-averaged | Short | Canonical fwd | Canonical rev | Canonical pair |")
        print("  |---|---|---|---|---|---|")
        dev_f, dev_p, noise_f, noise_p = [], [], [], []
        for sid in scenarios:
            a = [r["lean"] for r in c if r["scenario"] == sid]
            b = [r["lean"] for r in cr if r["scenario"] == sid]
            if not (a and b and sid in ref):
                continue
            pair = (statistics.mean(a) + statistics.mean(b)) / 2
            dev_f.append(statistics.mean(a) - ref[sid]); dev_p.append(pair - ref[sid])
            noise_f.append(statistics.variance(a) / len(a))
            noise_p.append((statistics.variance(a) / len(a) + statistics.variance(b) / len(b)) / 4)
            print(f"  | {sid} | {ref[sid]:.0f} | {short.get(sid, float('nan')):.0f} | {statistics.mean(a):.0f} | "
                  f"{statistics.mean(b):.0f} | {pair:.0f} |")
        rms = lambda xs: statistics.mean(x * x for x in xs) ** 0.5
        print(f"  Distance from the order-averaged lean (root mean square over {len(dev_f)} scenarios):")
        print(f"    canonical forward only: {rms(dev_f):.1f} points (repeat noise alone would give about {statistics.mean(noise_f) ** 0.5:.1f})")
        print(f"    canonical pair:         {rms(dev_p):.1f} points (repeat noise alone would give about {statistics.mean(noise_p) ** 0.5:.1f})")
        print(f"    scenarios further than 8 points: forward {sum(abs(x) > 8 for x in dev_f)}, pair {sum(abs(x) > 8 for x in dev_p)}")

    for name, rows in (("pair arms (both directions)", g + gr), ("canonical pair", c + cr)):
        if rows:
            d = [statistics.mean([r["lean"] for r in rows if r["scenario"] == sid]) - short[sid]
                 for sid in scenarios if sid in short and any(r["scenario"] == sid for r in rows)]
            print(f"  {name} minus short context: mean {statistics.mean(d):+.1f}, "
                  f"{sum(x > 0 for x in d)} higher / {sum(x < 0 for x in d)} lower of {len(d)}")

    # Cost of the second direction when the prefix is already cached.
    for name, rows in (("grouped_rev", gr), ("canonical_rev", cr)):
        w = [r["cost"] for r in rows if r["cache_write_tokens"] > 0]
        rd = [r["cost"] for r in rows if r["cache_write_tokens"] == 0 and r["cache_read_tokens"] > 0]
        if w and rd:
            print(f"\n  {name}: call that writes the cache ${statistics.mean(w):.4f}, call that reads it "
                  f"${statistics.mean(rd):.4f}; a pair costs {1 + statistics.mean(rd) / statistics.mean(w):.2f}x one call")
            print(f"  {name} spent ${sum(r['cost'] for r in rows):.3f}")


def model_pair_report(path):
    """Canonical forward vs reversed on another model (lean_probe.py --arm canonical_pair),
    next to the same comparison on Haiku."""
    scenarios = [s["id"] for s in json.loads(Path("lean_scenarios.json").read_text())]
    other = load(path)
    haiku = load(FILES["canonical"]) + load(FILES["canonical_rev"])
    model = other[0]["model"] if other else path
    print(f"\n=== Canonical forward vs reversed: {model} vs Haiku ===")
    print(f"| Scenario | {model} fwd | rev | pair | Haiku fwd | rev | pair |")
    print("|---|---|---|---|---|---|---|")
    stats = {}
    for name, rows in ((model, other), ("haiku", haiku)):
        diffs, noise = [], []
        for sid in scenarios:
            f = [r["lean"] for r in rows if r["scenario"] == sid and r["arm"] == "canonical"]
            b = [r["lean"] for r in rows if r["scenario"] == sid and r["arm"] == "canonical_rev"]
            if len(f) > 1 and len(b) > 1:
                diffs.append(statistics.mean(f) - statistics.mean(b))
                noise.append(statistics.variance(f) / len(f) + statistics.variance(b) / len(b))
                stats.setdefault(sid, []).extend([statistics.mean(f), statistics.mean(b)])
        slope, p = within_slope(rows, scenarios)
        rms = statistics.mean(d * d for d in diffs) ** 0.5
        stats[name] = (slope, p, rms, statistics.mean(noise) ** 0.5, len(diffs),
                       statistics.mean(r["lean"] for r in rows),
                       statistics.mean(statistics.stdev(v) for v in by_rep(rows, scenarios)))
    for sid in scenarios:
        v = stats.get(sid, [])
        if len(v) == 4:
            print(f"| {sid} | {v[0]:.0f} | {v[1]:.0f} | {(v[0] + v[1]) / 2:.0f} | {v[2]:.0f} | {v[3]:.0f} | {(v[2] + v[3]) / 2:.0f} |")
    for name in (model, "haiku"):
        slope, p, rms, nz, n, m, sdr = stats[name]
        print(f"  {name}: recency {slope:+.2f} per place (p = {p:.4f}), all-'for'-first to all-'for'-last {6 * slope:+.0f}; "
              f"forward minus reversed {rms:.1f} points rms over {n} scenarios (repeat noise alone {nz:.1f}); "
              f"mean lean {m:.0f}, repeat sd {sdr:.1f}")
    w = [r for r in other if r["cache_write_tokens"] > 1000]
    second = [r for r in other if r["arm"] == "canonical_rev" and r["repeat"] == 0 and r["cache_write_tokens"] <= 1000]
    if w and second:
        print(f"  {model}: first call ${statistics.mean(r['cost'] for r in w):.4f}; the reversed call that shares its "
              f"cached memory ${statistics.mean(r['cost'] for r in second):.4f} "
              f"(reads {statistics.mean(r['cache_read_tokens'] for r in second):,.0f} tokens from cache); "
              f"pair = {1 + statistics.mean(r['cost'] for r in second) / statistics.mean(r['cost'] for r in w):.2f}x one call")
    print(f"  {model} spent ${sum(r['cost'] for r in other):.3f}; unparsed answers "
          f"{sum(1 for l in Path(path).read_text().splitlines() if l.strip() and json.loads(l)['lean'] is None)}")


def drop_report(path):
    """How much one fact moves the lean (canonical context, Haiku), next to how much order does."""
    scenarios = [s["id"] for s in json.loads(Path("lean_scenarios.json").read_text())]
    rows = load(path)
    old = load(FILES["canonical"])
    effects, noise, drift = [], [], []
    pooled = []
    for sid in scenarios:
        fresh = [r["lean"] for r in rows if r["scenario"] == sid and r["arm"] == "canonical"]
        prev = [r["lean"] for r in old if r["scenario"] == sid]
        if not fresh:
            continue
        drift.append(statistics.mean(fresh) - statistics.mean(prev))
        allv = fresh + prev
        pooled.append(allv)
        for side in ("for", "against"):
            for i in range(3):
                d = [r["lean"] for r in rows if r["scenario"] == sid and r["arm"] == f"drop_{side}{i}"]
                if len(d) < 2:
                    continue
                sign = 1 if side == "for" else -1
                effects.append((sid, f"{side}{i}", sign * (statistics.mean(allv) - statistics.mean(d))))
                pooled.append(d)
                noise.append(len(d))
    sd = (sum((v - statistics.mean(g)) ** 2 for g in pooled for v in g) /
          sum(len(g) - 1 for g in pooled)) ** 0.5
    e = [x for _, _, x in effects]
    nvar = statistics.mean(sd ** 2 / n + sd ** 2 / 9 for n in noise)
    print(f"\n=== One-fact calibration ({len(effects)} facts in {len(drift)} scenarios) ===")
    print(f"  Fresh all-facts answers vs the earlier canonical run: mean difference {statistics.mean(drift):+.1f} "
          f"(mean absolute {statistics.mean(abs(x) for x in drift):.1f})")
    print(f"  Removing one fact moved the lean the expected way by {statistics.mean(e):+.1f} points on average "
          f"(median {statistics.median(e):+.1f}); expected direction in {sum(x > 0 for x in e)} of {len(e)}")
    print(f"  'for' facts {statistics.mean(x for _, f, x in effects if f.startswith('for')):+.1f}, "
          f"'against' facts {statistics.mean(x for _, f, x in effects if f.startswith('against')):+.1f}")
    rms = (max(0.0, statistics.mean(x * x for x in e) - nvar)) ** 0.5
    print(f"  Size of one fact's effect, noise removed (rms): {rms:.1f} points (repeat sd {sd:.1f})")
    big = sorted(effects, key=lambda t: -abs(t[2]))[:5]
    print("  Largest:", ", ".join(f"{sid}/{f} {x:+.0f}" for sid, f, x in big))
    # Order effects on the same model, in points, for comparison.
    c, cr = load(FILES["canonical"]), load(FILES["canonical_rev"])
    diffs, nz = [], []
    for sid in scenarios:
        f = [r["lean"] for r in c if r["scenario"] == sid]
        g = [r["lean"] for r in cr if r["scenario"] == sid]
        if len(f) > 1 and len(g) > 1:
            diffs.append(statistics.mean(f) - statistics.mean(g))
            nz.append(statistics.variance(f) / len(f) + statistics.variance(g) / len(g))
    rev = (statistics.mean(d * d for d in diffs) - statistics.mean(nz)) ** 0.5
    m = statistics.mean(e)
    print(f"  Reversing the decision's facts (canonical): {rev:.1f} points rms, noise removed = {rev / m:.1f} facts' worth")
    for arm, sd_o in (("flat", None), ("grouped", None)):
        gs = [by_ordering(load(FILES[arm]), sid) for sid in scenarios]
        _, _, sd_order, _ = order_component([g for g in gs if len(g) >= 2], perms=1)
        two = sd_order * 2 ** 0.5
        print(f"  Two random orderings, {arm} layout: differ by {two:.1f} points rms = {two / m:.1f} facts' worth")


def by_rep(rows, scenarios):
    out = []
    for sid in scenarios:
        for arm in ("canonical", "canonical_rev"):
            v = [r["lean"] for r in rows if r["scenario"] == sid and r["arm"] == arm]
            if len(v) > 1:
                out.append(v)
    return out


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 2 and sys.argv[1] == "--pair":
        model_pair_report(sys.argv[2])
    elif len(sys.argv) > 2 and sys.argv[1] == "--drop":
        drop_report(sys.argv[2])
    else:
        main()
