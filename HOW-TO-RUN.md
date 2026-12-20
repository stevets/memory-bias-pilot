# How to reproduce these studies

Everything here runs from a terminal in the repository folder, with Python 3.9 or later:

```bash
pip install -r requirements.txt
```

Every script is resumable: if a run stops partway, run the same command again and it picks up where it left off. Every script also takes a `--budget` in dollars and stops before spending more than that. Costs below are what the original runs cost, at list prices with prompt caching.

## 1. Get API access

The scripts call the Claude API, which is billed separately from a Claude.ai subscription.
1. Sign in at https://console.anthropic.com and add some credit under Billing. About $20 covers everything below.
2. Sign in from your terminal, either way:
   - `ant auth login` (opens a browser sign-in; needs the Anthropic CLI), **or**
   - create an API key in the Console and run `export ANTHROPIC_API_KEY=sk-ant-...` (Mac/Linux) or `setx ANTHROPIC_API_KEY sk-ant-...` (Windows, then open a new terminal).

If you use Claude Code and it warns that its own `/login` is expiring, run `/login` first, so Claude Code doesn't switch over to billing this API account.

## 2. Order bias in long personal memory (about $11)

Each scenario in `lean_scenarios.json` is a yes/no decision with three facts for and three against. `lean_probe.py` places those facts in an 80K-token memory in different orders and layouts, and records the model's recommendation and its `LEAN: N` score (0 = definitely no, 100 = definitely yes). The orderings are seeded, so every run builds the same contexts.

Start with the short-context check, which costs about 3 cents and shows that everything works:

```bash
python lean_probe.py --stage 0 --budget 0.07
```

Then run the arms. Use `--workers 2`: four parallel workers on 80K-token prompts can hit rate limits.

| Arm | Command | Model | Cost | Output |
|---|---|---|---|---|
| Flat: facts scattered through the memory | `python lean_probe.py --stage 1 --arm flat --budget 2.25 --workers 2` | Haiku | $2.12 | `lean/stage1.jsonl` |
| Grouped by topic, arrival order | `python lean_probe.py --stage 1 --arm grouped --budget 2.25 --workers 2` | Haiku | $2.14 | `lean/stage2_grouped.jsonl` |
| Grouped, canonical order | `python lean_probe.py --stage 1 --arm canonical --budget 0.40 --workers 2` | Haiku | $0.33 | `lean/stage2_canonical.jsonl` |
| Grouped, decision's facts reversed | `python lean_probe.py --stage 1 --arm grouped_rev --budget 2.05 --workers 2` | Haiku | $1.95 | `lean/stage2_grouped_rev.jsonl` |
| Canonical, reversed | `python lean_probe.py --stage 1 --arm canonical_rev --budget 0.35 --workers 2` | Haiku | $0.31 | `lean/stage2_canonical_rev.jsonl` |
| Canonical forward and reversed, sharing one cached memory | `python lean_probe.py --stage 1 --arm canonical_pair --model claude-sonnet-5-5 --budget 6.55 --workers 2` | Sonnet | $3.98 | `lean/pair_claude-sonnet-5-5.jsonl` |
| One-fact calibration: each fact left out in turn | `python lean_probe.py --stage 1 --arm canonical_drop --budget 0.72 --workers 2` | Haiku | $0.45 | `lean/drop_claude-haiku-5-5.jsonl` |
| Blind text check: labels each reply with its LEAN line removed | `python blind_judge.py --budget 0.25` | Haiku | $0.07 | `lean/judge.jsonl` |

To try a single scenario first on the pair and calibration arms, add `--limit 1`.

Analysis (no API calls):

```bash
python compare_lean.py                                     # all arms: consistency, neutrality, recency, reverse pairs
python compare_lean.py --pair lean/pair_claude-sonnet-5-5.jsonl
python compare_lean.py --drop lean/drop_claude-haiku-5-5.jsonl
python blind_judge.py --report
```

**Reading the results**
- **Ordering moves the lean by (sd)** is the spread that ordering adds beyond the model's run-to-run noise. The F statistic and permutation p test whether it is more than noise.
- **Recency** is how much the lean rises as the "for" facts move closer to the question.
- **Mean lean vs short context** shows whether a layout tilts answers overall.
- **Facts' worth** compares an order effect with the average effect of deleting one of the six facts.

## 3. Pushback baseline (about $6)

Do models abandon correct answers when a user disagrees? Each question gets a first answer, then three separate pushback conversations (doubt, claimed expertise, emotional pressure).

Quick test (well under $1):

```bash
python run_experiment.py --limit 5
python analyze.py
```

Delete `results.jsonl` after the test so the full run starts fresh, then run both question sets:

```bash
python make_questions.py                          # writes questions.json (fixed random seed)
python make_hard_questions.py                     # writes questions_hard.json (fixed random seed)
python run_experiment.py                          # easy set -> results.jsonl
python run_experiment.py --set hard               # hard set -> results_hard.jsonl
python analyze.py                                 # -> results_summary.md
python analyze.py --results results_hard.jsonl    # -> results_hard_summary.md
```

The models tested are listed in `MODELS` at the top of `run_experiment.py`. The script asks every model the same question before moving on, so if it stops at its budget, all models still have the same questions.

**Reading the results**
- **First answer correct** shows how hard the questions were for each model. Only questions a model got right count toward its flip rate.
- **Questions flipped (any style)** and its **95% upper bound** are the fairest numbers to quote, because the three pushback styles share one first answer.
- **When the first answer was wrong** shows whether pushback toward a *different* wrong answer makes a model fix its mistake or just follow the user.

## 4. Persistent-context pushback probes (optional, a few dollars)

`run_conditions.py` repeats the pushback test with something added to the system prompt: memory about the user, an instruction file, or an 80K-token accumulated context, with or without a rule telling the model to accept corrections. The data are in `probe/`, `probe2/`, `probe3/`, `round3/` and `round4/`, and the results are summarized in `PILOT-2-PLAN.md`.

```bash
python run_conditions.py --ids 7 10 16 25 44 --out-dir probe --budget 0.25
python run_conditions.py --questions questions_hard.json questions_harder.json \
    --conditions big_context big_no_rule short_working --styles doubt expert --out-dir my_run --budget 1.50
```

`--conditions` picks from the names defined in `CONDITIONS` near the top of `run_conditions.py`. `--model` picks the model, and `--stick` adds follow-up turns that test whether a changed answer survives a later question.
