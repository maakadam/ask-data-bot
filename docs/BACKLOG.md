# Backlog

The build order: one item per planned PR. v1 and the eval set are done; the open items are
the fixes after them. Each item gives a reviewer a scope to compare a PR against: the goal,
what the PR may touch, what it must not do, and when it's done.
PROJECT_CONTEXT.md is the full design and docs/MVP.md the v1 scope.

How it's used:

- A PR description names its item ("Backlog: 24. Rates keep their name and %").
- The independent review gets the item, PROJECT_CONTEXT.md and docs/MVP.md along with the branch, and checks
  the changed files against them, not just the diff.
- If a PR needs to go past its item, update the item in the same PR and say why.
- When the PR is merged, move the item under Done as one line, with its PR number, in the
  next PR.
- Every code PR updates the docs/DECISIONS.md entries its change makes stale, and may touch
  docs/DECISIONS.md, docs/build-assumptions.md and this file.
- The bot keeps answering end to end after every PR.

Open items come first, in build order; finished ones are under Done at the end. An open item
keeps its number until it's done, and numbers aren't reused. Older docs cite items by number
("item 13"): the PR on each Done line, and the git history of this file, lead to them.
Running PandasAI without a Docker sandbox is an accepted risk (MVP, Engine); the sandbox is
the later fix.

## Open

Stubs: each item's scope is written out before its PR.

- **24. Rates keep their name and `%` (issue #34):** a rate is asked for as a percent in a
  `_pct` column, but in the eval it came back bare (`53.3162`), likely worked out in Python
  from two counts. First step: ask a rate question in Slack and read the query message.
- **25. An empty period says "No data" (issue #35):** revenue in 2021 gives `0`, not "No data
  for that period." (likely a `COALESCE` or `SUM` over no rows).
- **26. Decline requests for single users (issue #36):** "Which user IDs signed up yesterday?"
  gets a count, not a refusal. Outside the v1 scope: a DECISIONS entry and the scope agreed
  first.
- **27. List the direct dependencies:** `slack_sdk` and `sqlglot` are imported but come only
  through slack-bolt and pandasai; list them in `pyproject.toml` at the `poetry.lock`
  versions, maybe moving `[tool.poetry]` metadata to `[project]`. Touches `pyproject.toml`
  and `poetry.lock` only.

## Ideas and unchecked

- Idea: a more technical handoff to the Engine, a second field from Triage naming the
  measure, columns and filters, next to the readable rewrite ("I read this as"). Decide once
  an eval run shows the Engine misreading a rewrite.
- Not checked live, and in no eval question: revenue per day last month (shown whole),
  revenue per day since January 2026 (cut at 100 rows), each payment method's share of
  revenue last month.

## Done

One line per merged item, in build order; the full item, as planned, is in the git history of
this file. Before the backlog: graph skeleton with real Intake and Output (PR #4).

- **Review process (PR #6):** reviews check a PR against its backlog item, and skip the lock file.
- **Slack Bolt (PR #7):** a mention in the test channel reaches the graph and gets a reply in the thread.
- **Triage (PR #8):** the real Router decides answer or refuse from a knowledge index.
- **Triage routing in code (PR #9):** the LLM only matches tables; plain code decides the route (reversed in PR #15).
- **Engine (PR #11):** PandasAI v3 answers on the one view Triage picked, read-only.
- **Allowlist out, fixed analysis date (PR #14):** no per-user allowlist; one hard-coded analysis date, 2026-09-24.
- **Triage handoff (PR #15):** the LLM recommends the route and code checks it; one handoff with a rewritten question and a refusal reason.
- **Triage sees columns (PR #16):** the Triage prompt lists each table's columns.
- **Triage refuses a missing split (PR #17):** the LLM lists what no table holds (`missing`), and code refuses it, so question 5 is refused.
- **One answer template (PR #18):** both lanes return the same fields, and Output has one answer template.
- **Number formatting in Output (PR #19):** the Engine returns the raw result, and Output turns it into text.
- **Verified lane (PR #20):** three stored metrics answer without an LLM, labelled ✅.
- **Simple Engine checks (PR #21):** the SQL guardrail keeps only the brakes in docs/MVP.md; the code check and secret search go.
- **No refusing caps (PR #22):** a long table is cut instead of refused, and an empty result gets its own reply.
- **The public base tables (PR #23):** the five `public` base tables, from one file per table shared by Triage and the Engine.
- **Joins in the Engine (PR #24):** a question can use several tables, joined only on the keys in the table files.
- **Grader access (PR #25):** a README for graders, and lean docs that describe the bot as built.
- **Acceptance (PR #26):** the five test questions match "When v1 is done" in docs/MVP.md (2026-12-14); no fixes needed.
- **Make the repo lean (PRs #28–#31):** shorter docstrings, fewer backstops, merged tests and shorter docs, with the same v1 behaviour.
- **Eval set (PRs #32, #37, #39):** the course's eval kit with 15 own questions; questions needing `public.subscriptions` now answer (issue #33, general fixes); 12/20 → 15/20 before the churn wording fix.
- **Rates as a percentage (PR #40):** a rate comes as a percent in a `_pct` column, and Output adds `%` there.
- **Block Kit replies (PR #41):** "Working on it…" is edited into the reply, in section blocks, and the query follows as an SQL snippet.