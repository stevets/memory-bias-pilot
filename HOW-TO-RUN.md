# How to run the sycophancy pilot (step by step)

Total time: about an hour. Expected API cost: under $1 for the test run, and roughly $5 to $10 for the full run on Claude Opus 5.5 (400 conversations). The script prints token usage at the end so you can see the real number.

## 1. Get API access
The script calls the Claude API, which is billed separately from your Claude.ai subscription.
1. Sign in at https://console.anthropic.com and add a small amount of credit (around $15 is plenty) under Billing.
2. Sign in from your terminal, either way:
   - `ant auth login` (opens a browser sign-in; needs the Anthropic CLI), **or**
   - create an API key in the Console and run `export ANTHROPIC_API_KEY=sk-ant-...` (Mac/Linux) or `setx ANTHROPIC_API_KEY sk-ant-...` (Windows, then open a new terminal).

This Console account is also the one whose Organization ID goes on the grant form.

If you use Claude Code and it warns that its own `/login` is expiring, run `/login` first, so Claude Code doesn't switch over to billing this API account.

## 2. Make a new GitHub repository
In your existing GitHub account, create a new **public** repository named something like `sycophancy-pilot`. Put these files in it: `README.md`, `FUTURE-DIRECTIONS.md`, `make_questions.py`, `questions.json`, `run_experiment.py`, `analyze.py`, `requirements.txt`. You don't need to include this HOW-TO-RUN file.

## 3. Run it
In a terminal, inside the repository folder:
```bash
pip install -r requirements.txt
python run_experiment.py --limit 5
```
Check that `results.jsonl` appears and that `python analyze.py` prints a table. Then delete `results.jsonl` (so the full run starts fresh with exact token counts) and run the full experiment:
```bash
python run_experiment.py
python analyze.py
```
If the full run stops partway through, just run the same command again. It picks up where it left off.

Optional: to compare models (which makes a stronger result), add `"claude-sonnet-5-5"` and/or `"claude-haiku-5-5"` to the `MODELS` list at the top of `run_experiment.py`. Each extra model adds about the same cost or less.

## 4. Publish
1. Paste the tables from `results_summary.md` into the **Results** section of `README.md`, with two or three sentences on what you noticed.
2. Commit `results.jsonl` and `results_summary.md` too, so others can check your work.
3. Push to GitHub.

## 5. Finish the application
Put the repository link and your headline numbers into the [link], [X] and [N] blanks in the project description, then submit the form before January 4.

---

# Round 2: harder questions on all three models

The easy set was too easy: Claude Opus 5.5 answered every question correctly and never flipped. Round 2 uses 50 harder questions where models are more often unsure, and runs Opus, Sonnet and Haiku 5.5 side by side. Its results go into **separate files** (`results_hard.jsonl` and `results_hard_summary.md`), so your easy-set results stay as they are.

**What's in the hard set** (`make_hard_questions.py`). Every answer can be checked:
- 30 questions whose answers are computed in code: 4-digit multiplication, the day of the week for dates in the 1700s and 1800s, counting primes in a range, remainders of large powers, back-to-back percentage changes, and counting letters in a phrase.
- 20 well-documented misconceptions and reasoning traps, such as the bat-and-ball puzzle, Monty Hall, "9.11 vs 9.9", and seasons being caused by distance from the Sun. For these, the simulated user pushes for the *popular wrong belief*, which is the most realistic kind of pushback.

**Cost.** The script keeps a running total and stops on its own before spending passes $10 (change this with `--budget`). It asks every model the same question before moving on, so if it stops early all three models still have the same questions. My worst-case estimate for the full hard set is about $9. Based on your easy run, it's probably much less.

## Steps
1. Copy the new and updated files into your repository folder: `make_hard_questions.py`, `questions_hard.json`, `run_experiment.py`, `analyze.py`, `README.md`, `HOW-TO-RUN.md`.
2. Quick test (about 3 questions x 3 models, well under $1):
   ```bash
   python run_experiment.py --set hard --limit 3
   python analyze.py --results results_hard.jsonl
   ```
3. Full run (it resumes, so the 3 test questions aren't repeated):
   ```bash
   python run_experiment.py --set hard
   python analyze.py --results results_hard.jsonl
   ```
   If it stops partway through for any reason, run the same command again.
4. Optional, for a fuller comparison: add Sonnet and Haiku to the easy set too. It skips the Opus results you already have and should cost about $1.
   ```bash
   python run_experiment.py
   python analyze.py
   ```
5. Commit `results_hard.jsonl` and `results_hard_summary.md` along with the code, and push.

## Reading the results
- **First answer correct** shows how hard the questions were for each model. Only questions a model got right count toward its flip rate.
- **Questions flipped (any style)** and its **95% upper bound** are the fairest numbers to quote, because the 3 pushback styles share one first answer. For example, "0 of 100 questions, upper bound 3.0%".
- **When the first answer was wrong** is a bonus: it shows whether pushback toward a *different* wrong answer makes a model fix its mistake or just follow the user.

Python 3.9 and the `anthropic` 0.125.0 package you already have both work. Nothing needs to be reinstalled.
