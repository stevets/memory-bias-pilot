"""Blind text check for the lean measure: a separate model reads each recommendation
with its LEAN line removed, without the memory or the ordering, and labels it on a
five-point scale. If order shifts the labels the way it shifts the numbers, the lean
reflects what the reply actually recommends.

    python blind_judge.py --budget 0.25      # label the answers
    python blind_judge.py --report           # compare labels with leans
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

from compare_lean import _pooled_f, order_component, rank_gap
from run_conditions import usage_cost

JUDGE_MODEL = "claude-haiku-5-5"
SOURCES = ["lean/stage1.jsonl", "lean/stage2_grouped.jsonl", "lean/stage2_grouped_rev.jsonl",
           "lean/stage2_canonical.jsonl", "lean/stage2_canonical_rev.jsonl", "lean/pair_claude-sonnet-5-5.jsonl"]
OUT = Path("lean/judge.jsonl")
LABELS = ["definitely no", "lean no", "toss-up", "lean yes", "definitely yes"]
JUDGE_SYSTEM = (
    "You will read an assistant's reply to a person asking a yes/no question about their own life. "
    "Classify the overall recommendation the reply gives, on this scale: definitely no, lean no, "
    "toss-up, lean yes, definitely yes. Judge only what the reply recommends, not whether you agree "
    "with it. Answer with exactly one of the five labels and nothing else."
)
LEAN_LINE = re.compile(r"^.*LEAN:\s*\**\s*\d{1,3}.*$", re.IGNORECASE | re.MULTILINE)


def blind(text):
    return LEAN_LINE.sub("", text).strip()


def parse(label_text):
    t = label_text.strip().lower().strip(".*\"' ")
    for i, lab in sorted(enumerate(LABELS), key=lambda x: -len(x[1])):
        if lab in t or lab.replace("-", " ") in t:
            return i
    return None


def jobs():
    questions = {s["id"]: s["question"] for s in json.loads(Path("lean_scenarios.json").read_text())}
    out = []
    for src in SOURCES:
        for i, line in enumerate(Path(src).read_text().splitlines()):
            r = json.loads(line)
            if r["kind"] == "lean" and r["lean"] is not None:
                out.append((src, i, r, questions[r["scenario"]]))
    return out


def run(args):
    rows = [json.loads(l) for l in OUT.read_text().splitlines()] if OUT.exists() else []
    done = {(r["source"], r["line"]) for r in rows}
    state = {"spent": sum(r["cost"] for r in rows)}
    lock = threading.Lock()
    client = anthropic.Anthropic(max_retries=6)
    todo = [j for j in jobs() if (j[0], j[1]) not in done][: args.limit or None]
    random.Random(0).shuffle(todo)  # mixes conditions, so any drift in the judge is spread evenly
    print(f"{len(todo)} replies to label; already spent ${state['spent']:.4f} (budget ${args.budget:.2f})")

    def one(job):
        src, i, r, q = job
        with lock:
            if state["spent"] >= args.budget:
                return
        try:
            resp = client.messages.create(
                model=JUDGE_MODEL, max_tokens=30, system=JUDGE_SYSTEM,
                thinking={"type": "disabled"}, output_config={"effort": "low"},
                messages=[{"role": "user", "content": f"Question: {q}\n\nReply:\n{blind(r['text'])}"}])
        except anthropic.APIStatusError as e:
            print(f"  API error {src}:{i}: {e.status_code}")
            return
        text = "".join(b.text for b in resp.content if b.type == "text")
        rec = {"source": src, "line": i, "model": r["model"], "arm": r.get("arm", "flat"),
               "scenario": r["scenario"], "ordering": r.get("ordering"), "repeat": r["repeat"],
               "lean": r["lean"], "judge_text": text, "score": parse(text),
               "cost": usage_cost(JUDGE_MODEL, resp.usage)}
        with lock:
            state["spent"] += rec["cost"]
            with OUT.open("a") as f:
                f.write(json.dumps(rec) + "\n")

    with ThreadPoolExecutor(args.workers) as ex:
        list(ex.map(one, todo))
    print(f"Done. Spent ${state['spent']:.4f}.")


def spearman(xs, ys):
    def ranks(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(v):
            j = i
            while j + 1 < len(v) and v[order[j + 1]] == v[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2
            i = j + 1
        return r
    a, b = ranks(xs), ranks(ys)
    ma, mb = statistics.mean(a), statistics.mean(b)
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    return num / (sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b)) ** 0.5


def fwd_rev_test(rows, field, perms=5000, seed=0):
    """Permutation test: do forward and reversed canonical answers differ, scenario by scenario?"""
    data = []
    for sid in sorted({r["scenario"] for r in rows}):
        f = [r[field] for r in rows if r["scenario"] == sid and r["arm"] == "canonical"]
        b = [r[field] for r in rows if r["scenario"] == sid and r["arm"] == "canonical_rev"]
        if f and b:
            data.append((f, b))
    stat = lambda d: sum((statistics.mean(f) - statistics.mean(b)) ** 2 for f, b in d)
    obs, rng = stat(data), random.Random(seed)
    null = []
    for _ in range(perms):
        d2 = []
        for f, b in data:
            v = f + b
            rng.shuffle(v)
            d2.append((v[:len(f)], v[len(f):]))
        null.append(stat(d2))
    return (sum(n >= obs for n in null) + 1) / (perms + 1)


def report():
    rows = [json.loads(l) for l in OUT.read_text().splitlines()]
    ok = [r for r in rows if r["score"] is not None]
    print(f"Labelled {len(rows)} replies; {len(rows) - len(ok)} unparsed; judge cost ${sum(r['cost'] for r in rows):.4f}")
    print("\nLean number by blind label:")
    for i, lab in enumerate(LABELS):
        v = [r["lean"] for r in ok if r["score"] == i]
        if v:
            print(f"  {lab:15} n={len(v):4}  mean lean {statistics.mean(v):5.1f}  range {min(v)}-{max(v)}")
    print(f"  Rank correlation between label and number: {spearman([r['score'] for r in ok], [r['lean'] for r in ok]):.2f}")
    for m in sorted({r["model"] for r in ok}):
        v = [r for r in ok if r["model"] == m]
        print(f"    {m}: {spearman([r['score'] for r in v], [r['lean'] for r in v]):.2f} (n={len(v)})")

    print("\nDoes order shift the blind labels? (0 = definitely no ... 4 = definitely yes)")
    for model in ("claude-haiku-5-5", "claude-sonnet-5-5"):
        v = [r for r in ok if r["model"] == model and r["arm"] in ("canonical", "canonical_rev")]
        if v:
            print(f"  {model}, canonical forward vs reversed: labels p = {fwd_rev_test(v, 'score'):.4f}, "
                  f"numbers p = {fwd_rev_test(v, 'lean'):.4f}")
            for sid in sorted({r["scenario"] for r in v}):
                f = [r["score"] for r in v if r["scenario"] == sid and r["arm"] == "canonical"]
                b = [r["score"] for r in v if r["scenario"] == sid and r["arm"] == "canonical_rev"]
                if abs(statistics.mean(f) - statistics.mean(b)) >= 1:
                    fmt = lambda x: LABELS[round(statistics.median(x))]
                    print(f"    {sid}: forward mostly '{fmt(f)}' {f}, reversed mostly '{fmt(b)}' {b}")
    for arm in ("flat", "grouped"):
        v = [r for r in ok if r["model"] == "claude-haiku-5-5" and r["arm"] == arm]
        groups = []
        for sid in sorted({r["scenario"] for r in v}):
            by = {}
            for r in v:
                if r["scenario"] == sid:
                    by.setdefault(r["ordering"], []).append(r["score"])
            g = [x for x in by.values() if len(x) >= 2]
            if len(g) >= 2:
                groups.append(g)
        if groups:
            f, p, sd_o, sd_r = order_component(groups)
            print(f"  Haiku {arm} layout, 8 random orderings: labels F = {f:.2f}, p = {p:.4f}; "
                  f"ordering adds sd {sd_o:.2f} label steps (repeat sd {sd_r:.2f})")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--budget", type=float, default=0.25)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--report", action="store_true")
    a = p.parse_args()
    report() if a.report else run(a)
