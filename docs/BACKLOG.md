# MVP backlog

The planned PRs from here to v1, in order. Each item gives a reviewer a scope to compare a PR
against: the goal, what the PR may touch, what it must not do, and when it's done.
PROJECT_CONTEXT.md is the full design and docs/MVP.md the v1 scope; this file is the build order.

How it's used:

- A PR description names its item ("Backlog: 2. Slack Bolt").
- The independent review gets the item, PROJECT_CONTEXT.md and docs/MVP.md along with the branch, and checks
  the changed files against them, not just the diff.
- If a PR needs to go past its item, update the item in the same PR and say why.
- When the PR is merged, move the item under Done as one line, with its PR number, in the
  next PR.
- Every code PR updates the docs/DECISIONS.md entries its change makes stale, and may touch
  docs/DECISIONS.md, docs/build-assumptions.md and this file.
- The bot keeps answering end to end after every PR.

Open items come first, in build order; finished ones are under Done at the end. Numbers stay
as given, so 6 and 7 keep theirs. Item 8 (PandasAI in a Docker sandbox) left v1 with
docs/MVP.md: running without it is an accepted risk (MVP, Engine), and it is the later fix.
Its number isn't reused.

## 22. Eval set

- **Goal:** an honest score for the bot and one clear fix, with the course's eval kit
  (`Future-Proof-DS/slackbot-eval`) copied into `eval/`. Three steps, one PR each:
  1. `feature/eval-kit`: the kit in `eval/`, `ask_bot()` in `eval/connect.py` calls the bot's
     graph directly (no Slack); no live calls.
  2. `docs/eval-ground-truth`: 15 own questions next to the 5 starters (the five in
     tests/test-questions.md first), expected answers worked out with SQL on the data, not from
     the bot; a baseline run.
  3. `fix/…`: the failure that matters most, fixed in a general way (no note for one
     question); a re-run and a short note on what failed, why, and which questions moved.
- **May touch:** `eval/`, `ask_data_bot/main.py` (step 1), the code the fix needs (step 3),
  tests, docs.
- **Out of scope:** LangSmith or any outside tracing; LLM-graded checks; new dependencies.
- **Done when:**
  - `poetry run python eval/run_eval.py` runs all 20 questions, and importing `eval/connect.py`
    starts nothing.
  - Baseline and after-fix runs are in `eval/runs/`, checked for personal data.
  - The fix and its note are in its PR and in docs/DECISIONS.md.

## 19. Block Kit replies (stretch, optional)

- **Branch:** `feature/block-kit`
- **Goal:** the answer laid out in Slack blocks, with a "Show query" button in place of the
  second message. The stretch goal in docs/MVP.md: built only if you decide to, and it never
  holds up Acceptance.
- **May touch:** `ask_data_bot/output/`, `slack_app.py`, tests; Interactivity on in the Slack
  app (by hand).
- **Out of scope:** charts, follow-ups, any change to the lanes.
- **Done when:**
  - The answer is posted in blocks; "Show query" posts the query in the thread.
  - A long table is split so no section block holds more than 3,000 characters.
  - Offline tests with a fake Slack client; the smoke test still passes.

## For the evals (after v1)

Found in Acceptance, left for the eval set (user's choice, 2026-12-14):

- Question 4 got "couldn't answer" once (the Engine gave no answer, `step=engine
  decision=no_answer`) and was answered correctly when asked again. The log doesn't say
  which of the Engine's no-answer cases it was.
- Idea (user, 2026-12-14): a more technical handoff to the Engine, a second field from Triage
  naming the measure, columns and filters, next to the readable rewrite ("I read this as").
  Decide once an eval run shows the Engine misreading a rewrite.
- Hand checks not run live: revenue by region last month (joins), revenue per day last month
  (shown whole), revenue per day since January 2026 (cut at 100 rows), revenue in 2021 (no
  data), each payment method's share of revenue last month.

## Done

One line per merged item, in build order; the full item, as planned, is in the git history of
this file. Before the backlog: graph skeleton with real Intake and Output (PR #4).

- **1. Review process (PR #6):** reviews check a PR against its backlog item, and skip the lock file.
- **2. Slack Bolt (PR #7):** a mention in the test channel reaches the graph and gets a reply in the thread.
- **3. Triage (PR #8):** the real Router decides answer or refuse from a knowledge index.
- **5. Triage routing in code (PR #9):** the LLM only matches tables; plain code decides the route (reversed in item 10).
- **4. Engine (PR #11):** PandasAI v3 answers on the one view Triage picked, read-only.
- **9. Allowlist out, fixed analysis date (PR #14):** no per-user allowlist; one hard-coded analysis date, 2026-09-24.
- **10. Triage handoff (PR #15):** the LLM recommends the route and code checks it; one handoff with a rewritten question and a refusal reason.
- **11. Triage sees columns (PR #16):** the Triage prompt lists each table's columns.
- **20. Triage refuses a missing split (PR #17):** the LLM lists what no table holds (`missing`), and code refuses it, so question 5 is refused.
- **12. One answer template (PR #18):** both lanes return the same fields, and Output has one answer template.
- **7. Number formatting in Output (PR #19):** the Engine returns the raw result, and Output turns it into text.
- **13. Verified lane (PR #20):** three stored metrics answer without an LLM, labelled ✅.
- **14. Simple Engine checks (PR #21):** the SQL guardrail keeps only the brakes in docs/MVP.md; the code check and secret search go.
- **15. No refusing caps (PR #22):** a long table is cut instead of refused, and an empty result gets its own reply.
- **16. The public base tables (PR #23):** the five `public` base tables, from one file per table shared by Triage and the Engine.
- **17. Joins in the Engine (PR #24):** a question can use several tables, joined only on the keys in the table files.
- **18. Grader access (PR #25):** a README for graders, and lean docs that describe the bot as built.
- **6. Acceptance (PR #26):** the five test questions match "When v1 is done" in docs/MVP.md (2026-12-14); no fixes needed.
- **21. Make the repo lean (PRs #28–#31):** shorter docstrings, fewer backstops, merged tests and shorter docs, with the same v1 behaviour.
