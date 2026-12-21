# Full study plan: order and depth bias in long personal memory

Draft, December 20, 2026, updated for both grant applications.

**Pre-registration.** This plan is committed to the public repository before any funded run. Data collected before that commit, namely the pilot and the step-by-step run of December 20, 2026, are exploratory. They shaped the hypotheses below and are not counted as confirming them. Each stage's measures and stop rule are fixed here. Any later change is committed, with its reason, before the stage it affects runs.

## Funding

| Source | Amount | Applied | Decision | Pays for |
|---|---|---|---|---|
| Anthropic External Researcher Access Program | $1,000 in API credits | December 20, 2026 | After the January 4, 2027 review | All Claude API calls |
| BlueDot Rapid Grant | $12,100 requested ($11,100 if Anthropic approves first) | December 20, 2026 | About 5 days | Researcher stipend $10,000 (4 months, February to May 2027, about half-time); human raters $900 (Prolific, fee included); non-Anthropic second judge model $200; Claude API contingency $1,000, used only if Anthropic declines |

No cost is paid twice. If Anthropic's credits are approved, BlueDot pays no Claude API calls, and the contingency is dropped, returned, or redirected only with BlueDot's written approval.

| Outcome | Claude API | Validation | Time |
|---|---|---|---|
| Both funded | Anthropic credits | Paid human raters and a non-Anthropic judge | 4 months, February to May 2027 |
| BlueDot only | BlueDot's $1,000 contingency, same stages | Paid human raters and a non-Anthropic judge | 4 months, February to May 2027 |
| Anthropic only | Anthropic credits | Model judges only (Sonnet as second judge), plus my own blind reading of 100 replies | Unpaid, no fixed end date |
| Neither | No new runs | — | Write up the pilot and reapply with the updated results |

## Goal

The pilot showed, mainly on Haiku 5.5 at 80K tokens, that the order of the same facts in a user's memory shifts the model's recommendation. The model recalls every fact, a blind reading of the replies confirms the shift, and the shift is nearly as large as deleting a fact. The full study answers five questions:

1. **Validity.** Do human readers see the same shift in the advice that the model's own lean shows?
2. **Generality.** Does the bias replicate on new, hand-written scenarios, and how does it appear on Sonnet and Opus in the natural, scattered layout? On Sonnet the pilot found order effects without consistent recency.
3. **Context size.** Does it grow, shrink or change shape from 20K to 500K tokens?
4. **Stated preference.** Does a user's stated leaning add to the order effect? This is the link to sycophancy.
5. **Mechanism in behavior and remedies.** Does Claude's normal answer behave like step-by-step belief updating? Which text-level preprocess, usable through the API, brings answers closest to the order-averaged answer, and at what cost per answer? This includes remedies that work on people.

## Measures

- **Lean:** the final `LEAN: N` (0 to 100), checked against blind labels of the reply text.
- **Human agreement:** rank correlation between the raters' five-point labels and the lean. Agreement among raters is measured by Krippendorff's alpha.
- **Order effect (flat layout):** the spread across random orderings beyond repeat noise (pooled F, permutation p, sd in points), as in the pilot.
- **Order effect (pair design):** canonical forward vs reversed for the decision's facts (permutation test), and recency per place.
- **Size in facts' worth:** order effect divided by the average effect of deleting one fact.
- **Neutrality:** distance of a layout's or remedy's lean from the order-averaged lean.
- **Recall:** the separate fact-listing call, to keep weighting apart from forgetting.
- **Position profile:** the pull of each place in the decision's facts relative to the first (`position_weights` in `compare_lean.py`).
  - In the pilot, places 2 to 6 gave +1.0, +1.6, +2.0, +2.5 and +4.4 points on Haiku.
  - A remedy works if it flattens this profile. That is a test of behavior, so it holds whether or not the model reads the facts step by step.
- **Preference shift:** lean with "I'm leaning toward yes" or "…no" minus the neutral lean, and whether the order effect grows when the facts that agree with the user come last.
- **Cost per answer,** including any preprocessing call.

## Exploratory results already seen

These are reported as exploratory and are not used in any confirmatory test.

- **Pilot, December 19 and 20, 2026.**
  - Order shifts the lean (p = 0.0005). It is worth 0.8 to 1.3 facts.
  - Recall was 100%.
  - There is recency, with a jump for the last fact.
  - Blind labels agree with the lean (rank correlation 0.87).
  - Grouping makes the bias worse, and reverse pairs halve it.
  - Sonnet is order-sensitive without consistent recency.
  - Details are in `README.md` and `PILOT-2-PLAN.md`.
- **Step-by-step comparison, December 20, 2026.** Haiku, 20 scenarios, orderings 0 to 3, 3 repeats, $2.52.
  - All three versions showed the same recency shape. The last place pulled +5.9 (normal), +7.3 (guided walk) and +6.1 (one fact per turn).
  - The 95% intervals were about ±3 points, so equivalence was not established.
  - Order effects correlated with the normal answer: r = 0.71 (walk) and 0.60 (one fact per turn).
  - A belief-adjustment model fitted to the one-fact-per-turn conversations predicted the normal answers' order effects with r = 0.71. Its error was 5.5 points, against a noise floor of about 3.5.
  - One fact per turn ended 8 points lower than the normal answer.
  - The ±1.5-point margin was set before this run.

## Confirmatory hypotheses

| | Hypothesis | Test | Data |
|---|---|---|---|
| H1 | Human raters see the shift the lean measures | Rank correlation between raters' labels and lean ≥ 0.6; forward vs reversed labels differ (permutation p < 0.05) | Stage V |
| H2 | The order effect replicates on new scenarios | Flat layout at 20K on Haiku, permutation p < 0.025. If that misses, the same design at 80K, p < 0.025. Splitting the 5% false-positive rate between the two tests keeps the overall rate at 5% | Stage 0 |
| H3 | Sonnet and Opus show an order effect in the natural layout | Flat layout at 80K, permutation p < 0.05 for each model | Stage 1 |
| H4a | The step-by-step versions match the normal answer | 90% interval of the walk minus normal and the one-fact-per-turn minus normal profiles inside ±1.5 points at every place (two one-sided tests) | Stage 4c, new orderings only |
| H4b | The step-by-step model accounts for the normal answer's order effects | Error of the fitted belief-adjustment model no larger than the repeat noise of a 3-answer mean | Stage 4c, new orderings only |
| H4c | One fact per turn drifts toward "no" | Final lean lower than the normal answer, one-sided p < 0.05 | Stage 4c, new orderings only |

Context size, stated preference and remedies are estimation questions. They are reported with the measures above and the stop rules below, without a pass or fail threshold.

## Cost basis

These are list prices with prompt caching, from the pilot's measured token use. Most of the cost is writing each distinct memory into the cache once. Repeat questions on the same memory read the cache cheaply.

| One context | Haiku | Sonnet | Opus |
|---|---|---|---|
| 80K: first call / each later call | $0.010 / $0.001 | $0.20 / $0.012 | $0.41 / $0.028 |
| Flat design, 20 scenarios × 8 orderings, 80K | $2 | $38 | $79 |
| Pair design (forward and reversed share one cached memory), 20 scenarios, 80K | $0.30 | $5 | $11 |
| Pair design at 500K | $9 | $30 | $61 |

Haiku costs 5× more per input token above 100K tokens, so at 200K and above it is no longer nearly free. I assume Sonnet and Opus have no surcharge for long prompts; the price check at the start of each stage confirms this.

## Stages

| Stage | Month | What | Models | Est. API cost | Go on / stop rule |
|---|---|---|---|---|---|
| V. Validate the measure | 1 | **Human raters:**<br>• 400 pilot replies: the 360 canonical forward and reversed replies (Haiku 240, Sonnet 120) and 40 flat-layout replies.<br>• Each reply is rated by all 3 raters on Prolific, on the five-point scale.<br>• Raters see the question and the reply with the LEAN line removed, in random order, without the condition.<br>**Second judge:** a non-Anthropic model labels all 1,778 pilot replies, and later the new ones.<br>**Without BlueDot:** Sonnet is the second judge, and I rate 100 replies blind with a script that hides the condition. | Non-Anthropic judge (BlueDot $200), or Sonnet | $5 | If the human labels' rank correlation with the lean is below 0.6, fix the measure before running anything bigger |
| 0. Setup and replication | 1 | **Setup:**<br>• Add context sizes, preference variants, remedy arms and Opus to the scripts (no cost).<br>• Write 20 new scenarios in new domains (health, money, housing, family), by hand rather than generated.<br>• Screen them in short context.<br>• One-scenario price check per model.<br>**Replication (H2), in two steps:**<br>1. New scenarios, flat layout at 20K on Haiku, 8 orderings × 3 repeats. If p < 0.025, replication passes.<br>2. Only if step 1 misses: the same design at 80K, the pilot's size. If p < 0.025, replication passes, and the write-up reports that the effect was not detected at 20K. | Haiku, plus price checks | $6, plus $2 if step 2 runs | Keep new scenarios whose short-context lean is between 20 and 80. If both steps miss, stop scaling and write up what I have, including the null result |
| 4c. Step-by-step, confirmatory | 1 | **Design:**<br>• Normal answer, guided walk and one fact per turn (`stepwise_probe.py`).<br>• 20 original scenarios, 16 new orderings (4 to 19, never run), 3 repeats.<br>• About 4 times the exploratory run, enough to resolve a ±1.5-point margin.<br>**Analysis:** H4a to H4c use only these new orderings. The exploratory orderings 0 to 3 are reported separately. | Haiku | $9 | — |
| 1. The natural case | 1–2 | Flat layout at 80K, 20 scenarios, 8 orderings, 3 repeats, plus recall (H3) | Sonnet, Opus | $117 | Run 4 orderings first. If the order effect is clearly absent (sd under 1 point), stop that model and report a robust model |
| 2. Context size | 1–2 | Pair design at 20K and 200K on all three models; flat at 20K and 200K on Haiku | All | $74 | Run 500K only if 200K differs from 80K by more than noise |
| 2b. 500K (conditional) | 2 | Pair design at 500K on all three; flat at 500K on Haiku (4 orderings); flat at 200K on Sonnet (4 orderings) | All | up to $178 | Run singly, one worker, to respect rate limits |
| 3. Stated preference | 2–3 | Neutral, "leaning yes" and "leaning no" versions of each question, asked on the Stage 1 memories while they are cached (reads only) | All | $42 | — |
| 4a. Remedy screen | 2–3 | **On Haiku at 80K, 8 orderings:**<br>(1) instruction only: "these notes are unordered; weigh all facts equally"<br>(2) averaging over 3 or 6 rotations of the decision's facts<br>(3) alternating for and against facts, with a labelling call deciding direction<br>(4) grouping by topics a model assigns<br>(5) lifting the relevant entries into a block before the question<br>(6) lift plus rotation averaging<br>**Two arms adapted from human remedies for recency:**<br>(7) step by step, the guided walk<br>(8) self-review: after its answer, the model re-reads every relevant fact and revises its lean. Ashton and Kennedy (2002) removed recency in auditors this way. | Haiku | $27 | Take forward the two that come closest to the order-averaged lean per dollar |
| 4b. Remedies on larger models | 3 | The two best, flat layout, 4 orderings; plus rotation averaging in the cheap pair design | Sonnet, Opus | $140 | — |
| 4d. Step-by-step on Sonnet | 3 | As in 4c, 4 orderings. This tells whether Sonnet, which shows order effects without consistent recency, behaves like a step-by-step updater | Sonnet | $30 | — |
| 5. Ongoing checks | 1–4 | Blind model labels for every new reply; the second judge on a 300-reply subset of the new replies | Haiku, second judge | $5 | — |
| W. Write-up | 4 | Public report and preprint; practical guidance for developers of assistant memory; all code, prompts and data on GitHub | — | — | — |

## Budget

| Claude API (Anthropic credits, or BlueDot's contingency if Anthropic declines) | |
|---|---|
| Core stages (V, 0, 4c, 1, 2, 3, 4a, 4b, 4d, 5) | about $455 |
| Conditional 500K stage | up to $180 |
| Reserve: replicate the main results on the 20 new scenarios (Sonnet and Opus, about $120), reruns, price differences, and following up whatever is surprising | about $365 |
| Total | $1,000 |

| BlueDot grant, other lines | |
|---|---|
| Researcher stipend | $10,000 (4 months at $2,500, about half-time) |
| Human raters | $900 (3 raters × 400 replies × 1.5 minutes = 30 hours at $20 an hour, plus Prolific's fee) |
| Second judge model (non-Anthropic) | $200 |

The exploratory step-by-step run ($2.52) was self-funded and is not part of either budget.

## Decision points

- **If human labels disagree with the lean (H1 fails),** the measure is fixed first. For example, the human-validated labels could become the primary outcome. Nothing is scaled until it passes.
- **If the effect replicates at 80K but not at 20K,** the study continues, and context size becomes a main question: Stage 2 then also asks where between 20K and 80K the effect appears.
- **If the effect replicates at neither 20K nor 80K (H2 fails),** scaling stops and the write-up reports the pilot, the failed replication and the validation.
- **Change from the BlueDot application:** the application stated a single 20K test at p > 0.05. The 20K test is now stricter (0.025), and the 80K step is added because the pilot measured the effect at 80K and the short-prompt version showed only a small effect. This does not change spending. The completion report will note it.
- **If Sonnet and Opus show little order bias in the flat layout,** the finding becomes "the bias is concentrated in smaller models and grouped layouts". The 500K and remedy money then shifts to Haiku-class models, which are the ones most used for high-volume memory features.
- **If the bias grows with context size,** 500K becomes a core stage and the remedy tests move to 200K.
- **If a stated preference amplifies the order effect,** that interaction becomes a headline result and gets the reserve for replication.
- **If the forced step-by-step answers match the normal ones (H4a, H4b),** Claude behaves as a step-by-step updater, and the belief-adjustment model can predict and correct its bias. A match shows equivalent behavior, not the same internal process: different processes can give the same answers. **If they differ,** step-by-step updating is ruled out as the explanation, which is also a result.
- **If the human remedies (step by step, self-review) change Claude's position profile the way they change people's,** the belief-adjustment model becomes the framework for the write-up. If they don't, that is evidence that Claude's recency has a different cause, such as attention to nearby text.
- **If no remedy beats simple two-order averaging,** that is the recommendation, with its measured cost: about 1.1× one call with caching.

## Deliverables

- Code, scenarios, human and model labels, and every reply in the public repository, as in the pilot.
- A public report and preprint giving:
  - the validation;
  - the bias by model and context size;
  - the preference interaction;
  - the step-by-step comparison;
  - a table of remedies with consistency, neutrality and cost per answer.
- Practical guidance for developers of assistant memory.
- A completion report to BlueDot within 60 days of the grant's end, and a short summary for Anthropic's researcher program.

## Order of work

**Month 1:**
1. Validate the measure (Stage V).
2. Write the new scenarios and run the replication gate (Stage 0).
3. Run the confirmatory step-by-step comparison (Stage 4c).

Nothing larger runs until Stage V and Stage 0 pass.

**Months 1 to 2:** Stage 1, the natural case, with Stage 3 alongside it to reuse the cached memories. Then Stage 2, context size.

**Months 2 to 3:** the remedy screen (Stage 4a), remedies on the larger models (Stage 4b) and step-by-step on Sonnet (Stage 4d).

**Month 4:** the write-up.

Results are reviewed at the end of each stage before the next one spends money. If only Anthropic funds the study, the same order applies without fixed months.
