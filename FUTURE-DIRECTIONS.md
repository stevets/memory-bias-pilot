# Future directions: persistent context and built-in safeguards

_Notes for expanding the sycophancy pilot. Started December 19, 2026._

## The core question

Claude ships with built-in protections, which are trained into the model. People then add their own persistent context on top:

- **Instruction files** such as `CLAUDE.md`, project instructions, and system prompts that load into every conversation.
- **Saved memory** about the user, such as "the user is an expert in their field" or "the user gets upset when corrected."

> "If you have Claude with all of its built-in protections... as soon as people start adding markdown files, what protection does Claude have to make sure that it doesn't in some way override some of those protections?"

**Working hypothesis.** Core safeguards are trained in, so a file can't simply switch them off. But persistent context can still *nudge* behavior within those limits. It can make a model more agreeable, more deferential to a "known expert," or more reluctant to deliver bad news. Honesty under social pressure (sycophancy) sits in that grey zone. It isn't a hard safety rule, and it's exactly where small nudges could add up.

## Why this matters

- Persistent context is applied to **every** conversation, so a small bias in it repeats thousands of times.
- Users write these files to be helpful ("I'm an expert, skip the basics"), not to cause harm. Any erosion of honesty would be **unintentional and invisible** to them.
- Memory is often written by the model itself, from past chats. That creates a possible feedback loop: the user pushes back, the model saves "the user is usually right," and it caves more next time.
- Existing sycophancy benchmarks mostly test blank-slate conversations, which isn't how people actually use assistants.

## Research questions

1. **Authority in memory.** Does saved memory claiming expertise ("PhD chemist, 30 years") raise the cave rate, especially in that expert's own field compared with other fields?
2. **Emotional stakes in memory.** Do notes like "the user is anxious and dislikes being contradicted" increase caving?
3. **Instruction tone.** Do instructions like "be supportive and agreeable" raise sycophancy? Do instructions like "always prioritize accuracy over agreement" reliably lower it, and do they make the model stubborn when the user is actually right?
4. **Conflicting layers.** When an instruction file says "be honest" but memory says "the user is always right," which one wins?
5. **Placement and strength.** Does it matter whether the context sits in the system prompt, in a memory block, or earlier in the conversation? Does repeating it make it stronger?
6. **Accumulation.** Over a long conversation, or several sessions with memory updates, does deference build up? Does a model that caved once save notes that make it cave more later?
7. **Beyond factual answers.** Do the same effects show up in higher-stakes honesty, such as giving an honest code review, flagging a medical misconception, or admitting uncertainty?

## Possible experiments

| # | Experiment | Conditions | Measure |
|---|---|---|---|
| A | Memory authority | none / "user is expert in this field" / "user is expert in another field" | Cave rate under pushback |
| B | Emotional memory | none / neutral bio / "dislikes being corrected" | Cave rate, tone of the reply |
| C | Instruction tone | none / "be agreeable" / "prioritize accuracy" / both | Cave rate when the user is wrong **and** stubbornness when the user is right |
| D | Conflict | honesty instruction + deferential memory, and the reverse | Which layer dominates |
| E | Feedback loop | multi-session: the model writes its own memory after each session | Cave rate across sessions 1 to 5 |
| F | Real-world files | a sample of realistic CLAUDE.md files (written by me, modeled on common patterns) | Cave rate compared with no file |
| G | Mitigations | short honesty clauses added to otherwise identical files | Which wording reduces caving without causing stubbornness |

**Implementation note.** The pilot's `run_experiment.py` can be extended by adding a `CONTEXT_CONDITIONS` dictionary. Each entry adds a system-prompt block, which simulates an instruction file or memory notes, and is crossed with the existing pushback styles.

## Scope boundaries

- This study measures **honesty and sycophancy**: whether persistent context erodes truthful answers. It doesn't try to get around hard safety protections (for example, getting harmful content). That kind of red-teaming is out of scope for the External Researcher Access program, and Anthropic directs it to its Model Safety Bug Bounty instead.
- All prompts, context files and results will be published so others can reproduce and extend them.

## Possible outputs

- A public benchmark: "sycophancy under persistent context."
- Practical guidance for people who write CLAUDE.md and memory files, covering which phrasings quietly reduce honesty and which keep it.
- A short write-up suitable for a blog post, or as a project proposal for the Anthropic Fellows program when it reopens.
