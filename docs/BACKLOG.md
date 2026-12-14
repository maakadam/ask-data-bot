# MVP backlog

The planned PRs from here to v1, in order. Each item gives a reviewer a scope to compare a PR
against: the goal, what the PR may touch, what it must not do, and when it's done.
PROJECT_CONTEXT.md is the full design and docs/MVP.md the v1 scope; this file is the build order.
The open items come from "Gaps between this spec and the build" in docs/MVP.md: each gap, or
part of one, lands in exactly one item, named under **Closes**.

How it's used:

- A PR description names its item ("Backlog: 2. Slack Bolt").
- The independent review gets the item, PROJECT_CONTEXT.md and docs/MVP.md along with the branch, and checks
  the changed files against them, not just the diff.
- If a PR needs to go past its item, update the item in the same PR and say why.
- When the PR is merged, move the item under Done, with its PR number, in the next PR.
- Every code PR updates the docs/DECISIONS.md entries its change makes stale, and may touch
  docs/DECISIONS.md, docs/build-assumptions.md and this file.
- The bot keeps answering end to end after every PR.

Open items come first, in build order; finished ones are under Done at the end. Numbers stay
as given, so 6 and 7 keep theirs. Item 8 (PandasAI in a Docker sandbox) left v1 with
docs/MVP.md: running without it is an accepted risk (MVP, Engine), and it is the later fix.
Its number isn't reused.

## 18. Grader access

- **Branch:** `docs/grader-access`
- **Goal:** the graders can test the bot themselves, and the docs describe the bot as built.
- **Closes:** "docs/DECISIONS.md still describes the v1 build as it is": the final check
  after the code items have updated their own entries.
- **May touch:** README.md, docs/DECISIONS.md, docs/build-assumptions.md. Widened in the
  build (user's choice, 2026-12-14): tests/test-questions.md, to drop question 3's rolling
  30-day MAU from `marts`, which the README points graders to and v1 can't answer.
- **Out of scope:** hosting, a public URL, HTTP mode.
- **Done when:**
  - The README says how to run the bot (`poetry run python -m ask_data_bot.main`, Socket
    Mode, no public URL), that it only answers while it runs, and how a grader asks a
    question in the test channel.
  - The graders are in the test channel, and the bot runs while they test (by hand).
  - No entry in docs/DECISIONS.md still describes the old build (`V1_VIEWS`, "not in the bot
    yet", no joins, the code check, the caps).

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

## 6. Acceptance

- **Branch:** `fix/...` per problem found.
- **Goal:** v1 is done (see "When v1 is done" in docs/MVP.md).
- **May touch:** whatever a failing test question points to, within v1 scope.
- **Done when:** you ask the five questions in `tests/test-questions.md` in the test channel
  and the replies match "When v1 is done" in docs/MVP.md. Issue #10 is closed once question 5
  is refused.

## Done

Kept as they were planned, so a PR can still be compared with its item.
Before the backlog: graph skeleton with real Intake and Output (PR #4).

### 1. Review process (PR #6)

- **Branch:** `repo/review-process`
- **Goal:** reviews check a PR against its backlog item, and skip the lock file.
- **May touch:** `.gitattributes`, AGENTS.md (Git section), docs/DECISIONS.md.
- **Out of scope:** code, tests, dependencies, a custom review skill.
- **Done when:**
  - `poetry.lock` shows as one line in `git diff --stat`.
  - AGENTS.md says: before pushing a PR that changes `ask_data_bot/`, `tests/` or `scripts/`,
    run an independent review of the branch with its backlog item and PROJECT_CONTEXT.md,
    check each finding, fix the confirmed ones and list the rest with the reason in the PR.
  - `poetry check --lock` is part of "Before every push".

### 2. Slack Bolt (PR #7)

- **Branch:** `feature/slack-bolt`
- **Goal:** a mention in the test channel reaches the graph and gets a reply in the thread.
- **May touch:** `ask_data_bot/main.py`, a new Slack module, `.env.example`, `pyproject.toml`
  and `poetry.lock` (slack-bolt, after a confirm), tests. Also `output/formatter.py`, for the
  "working on it…" template: every reply text comes from there (docs/DECISIONS.md, Output).
  And PROJECT_CONTEXT.md, the Intake line, after the per-user allowlist was cut.
- **Out of scope:** real Triage and Engine (the fakes stay), thread context, HTTP mode, a
  per-user allowlist (cut while building: the channel allowlist is enough for v1, and a list
  of people would get in the way of testers).
- **Done when:**
  - Socket Mode with tokens from env vars; the allowed channels come from an env var.
  - The mention is acked at once, and "working on it…" is posted only after Intake lets the
    question through (outside the allowed channels the bot posts nothing).
  - The final reply goes in the same thread.
  - Offline tests with a fake Slack client; the smoke test still passes.
  - You check by hand in the test channel that a mention gets the fake reply.

### 3. Triage (PR #8)

- **Branch:** `feature/triage`
- **Goal:** the real Router decides answer or refuse from a knowledge index.
- **May touch:** `ask_data_bot/triage/`, `main.py` (to pass the real `triage_fn`),
  `pyproject.toml` and `poetry.lock` (langchain-openai and PyYAML, after a confirm), tests.
  Also `ask_data_bot/knowledge/beam/`: the index is copied from ai-analyst-start, in a folder
  of its own so the Engine can use the same knowledge files (decided while building).
- **Out of scope:** ask back, confirm, thread context, the verified tag doing anything.
- **Done when:**
  - The index lists payments and users as answerable, its other tables (sessions, trials,
    subscriptions and the snapshot and mart tables) as "not in the bot yet", and anything else
    as "we don't have that data". Widened while building: the copied index has more tables
    than sessions and trials, and PROJECT_CONTEXT.md says data we have is "not in the bot yet".
  - The Router returns a `TriageDecision` that `graph.py` already accepts; a bad LLM reply
    ends in the couldn't-answer reply (existing safety net).
  - Offline tests with a fake LLM cover the three outcomes.

### 4. Engine (PR #11)

- **Branch:** `feature/engine`
- **Goal:** PandasAI v3 answers on the one view Triage picked, read-only.
- **May touch:** `ask_data_bot/engine/`, `main.py` (to pass the real `engine_fn`),
  `pyproject.toml` and `poetry.lock` (pandasai 3, pandasai-litellm, pandasai-sql[postgres],
  after a confirm), tests. Widened while building: docs/DECISIONS.md,
  docs/build-assumptions.md and this file, which every code PR updates.
- **Out of scope:** joins, the confirm step, the verified lane, views other than payments
  and users.
- **Done when:**
  - Connects only with the read-only role from env vars.
  - Guardrails: one semantic layer view, SELECT only, aggregates only (no personal data).
  - Returns an `EngineResult` with the result, the query and the assumptions.
  - Offline tests with a fake PandasAI; no database or LLM calls.

### 5. Triage routing in code (PR #9)

- **Branch:** `refactor/triage-routing`
- **Goal:** the LLM only matches the question to tables in the knowledge index; plain code
  decides the route. Added after the item 3 manual test: with the routing rules in the prompt,
  each fix moved another question (question 3 went to `public.users` as "users with an
  account", question 5 stayed "not in the bot yet" instead of "we don't have that data").
  Before Acceptance, because with the real Engine question 3 would post a wrong number.
- **May touch:** `ask_data_bot/triage/`, tests.
- **Out of scope:** changes to `TriageDecision`, `graph.py` or the output; ask back; joins.
- **Done when:**
  - The LLM returns the tables a question needs (empty when no table has the data), plus
    assumptions and a suggestion.
  - Code decides: no tables is "we don't have that data", two or more tables or one outside
    v1 is "not in the bot yet", one v1 table is an answer on that view, an unknown name ends
    in the couldn't-answer reply.
  - Offline tests cover each of those rules.
  - You check by hand in the test channel: the five test questions route as in Acceptance,
    plus churn and revenue by country (not yet) and revenue by payment method (answer).

### 9. Allowlist out, fixed analysis date (PR #14)

- **Branch:** `refactor/intake-and-date`
- **Goal:** Intake has no per-user allowlist, and the whole bot reads one hard-coded analysis
  date, 2026-09-24.
- **Closes:** "The per-user allowlist is still in the code" and "The analysis date is looked
  up per view at startup, not hard-coded, and Triage doesn't get it."
- **May touch:** `ask_data_bot/intake/`, `graph.py` (`make_graph` without `allowed_users`),
  `main.py`, `slack_app.py`, `ask_data_bot/engine/reasoner.py` (the per-view lookup goes),
  the Triage prompt, `output/formatter.py` (the footer), tests. Added while building: a new
  `ask_data_bot/config.py` (the constant, imported by Triage, the Engine and Output),
  `triage/router.py` (fills the date into the prompt), and `engine/semantic_layer.py` with
  the two schema files (their `event_column` only set the lookup, so it goes).
- **Out of scope:** the rewritten question, the rest of the answer template, the handoff.
- **Done when:**
  - No user check in Intake or `make_graph`; the channel allowlist is unchanged.
  - The analysis date is one constant in one place, and no query looks it up.
  - The Engine and the Triage prompt get it; "last month" reads as August 2026.
  - Every answer's footer says "Data up to 2026-09-24 · Question ID: …", and the date is no
    longer a line in the assumptions.
  - Offline tests cover the date in the Triage prompt, the Engine question and the footer.

### 10. Triage handoff (PR #15)

- **Branch:** `refactor/triage-handoff`
- **Goal:** the LLM recommends the route and the code checks it; Triage passes on one handoff
  (the table in MVP, Triage) with a rewritten question and a refusal reason.
- **Closes:** "Triage's code decides the route, there is no rewritten question or refusal
  reason, and the Engine gets only the question" (the rest of that gap is in item 17).
- **May touch:** `ask_data_bot/triage/` (prompts included), `graph.py` (`TriageDecision` and
  the state), `ask_data_bot/engine/reasoner.py` (what it is given), `output/formatter.py` (the
  refusal reply), tests.
- **Out of scope:** the verified route doing anything (item 13), the answer template (item
  12), several tables in one question (item 17), the confirm step.
- **Done when:**
  - One LLM call returns tables, assumptions, a recommended route (`exploratory` or
    `refuse`), a reason for a refusal and the rewritten question.
  - The code checks: table names in the index, an answer needs a table, else refuse; plus the
    temporary rule above. A bad LLM reply still ends in "couldn't answer".
  - The Engine gets the rewritten question, the tables and Triage's assumptions.
  - A refusal reads "We don't have that data: {reason}", escaped for Slack, or "We don't
    have that data." without a reason.
  - The churn note and the fixed suggestion are gone; the empty notes list stays.
  - Offline tests with a fake LLM cover each check.

### 11. Triage sees columns (PR #16)

- **Branch:** `fix/triage-columns`
- **Goal:** the Triage prompt lists each table's columns, so it can see that no table has the
  data in question 5.
- **Closes:** "Q5 is answered instead of refused (issue #10)." Not closed: by hand, question 5
  was still answered; item 20 takes it on.
- **May touch:** `ask_data_bot/triage/`, reading the Engine's schema files (not changing
  them), tests.
- **Out of scope:** new schema files, hand-written matching notes.
- **Done when:**
  - Each table in the prompt has its columns: name and one-line description, from the schema
    files.
  - Offline test: the prompt holds the columns of every loaded table.
  - You check by hand in the test channel that question 5 is refused with a reason.

### 20. Triage refuses a missing split (PR #17)

- **Branch:** `fix/triage-q5`
- **Goal:** Triage refuses a question whose measure a table holds but whose split no column
  holds, as question 5 needs. Added after item 11: with the columns listed, question 5 was
  still answered on `public.users`, with "signup device or country" as a stand-in for
  marketing channel.
- **Closes:** "Q5 is answered instead of refused (issue #10)", left open by item 11.
- **May touch:** `ask_data_bot/triage/prompts/system.md`, `ask_data_bot/triage/router.py`
  (`RouterReply` and `check_route`, only for the second step), tests, docs.
- **Out of scope:** the Engine's schema files (the `public.users` description offers
  "signup device", but they belong to the Engine), `index.yaml`, notes in `V1_NOTES`, an
  example about marketing or signups.
- **Done when:**
  - The prompt has one refusal example where the measure exists and the split doesn't, on
    another topic (revenue by customer age group).
  - Only if question 5 is still answered by hand after that: the LLM reply has a first field
    `missing` (the parts of the question no listed column holds), and `check_route` refuses
    any reply where it isn't empty, with the LLM's reason.
  - Offline tests cover the example in the prompt and, if built, the `missing` check.
  - You check by hand in the test channel that question 5 is refused with a reason, and
    questions 1 and 2 still get answers.

### 12. One answer template (PR #18)

- **Branch:** `feature/output-template`
- **Goal:** the lane result has the same fields for both lanes (MVP, Output), and Output has
  one answer template, laid out as the spec says.
- **Closes:** "Output assumes every answer is 🔍."
- **May touch:** `EngineResult` and the state in `graph.py`, `ask_data_bot/output/`,
  `ask_data_bot/engine/reasoner.py` (sets `label` and `tables`), `slack_app.py` (the second
  message), tests.
- **Out of scope:** number formatting (item 7), the Metrics lane (item 13), Block Kit.
- **Done when:**
  - The lane result has `ok`, `label`, `result`, `query`, `tables` and `assumptions`; the
    Engine sets 🔍.
  - The answer is, top to bottom: the label line, "I read this as: …", the result, "Based
    on:", the assumptions if any, the footer.
  - The query follows as a second message in the thread ("Query:" and a code block).
  - Couldn't answer reads "I couldn't answer this. Try rephrasing, or ask the analytics team."
  - Offline tests cover the template and the two messages; the smoke test still passes.

### 7. Number formatting in Output (PR #19)

- **Branch:** `refactor/output-formatting`
- **Goal:** the Engine returns the raw answer (a number or a table) and Output turns it into
  text, so all reply text is made in one place. Shrunk to the small version in docs/MVP.md
  (Output, Numbers).
- **Closes:** no gap: the spec's "Numbers" point, from the item 4 walkthrough and review F8.
- **May touch:** `EngineResult` and the state in `graph.py`, `ask_data_bot/output/`,
  `ask_data_bot/engine/reasoner.py` (`result_to_text` and `format_number` move out), tests.
- **Out of scope:** percentages, charts, the row cap (item 15).
- **Done when:**
  - Numbers get thousands separators everywhere, also in table cells.
  - A single number keeps its label from the query, for example `revenue_usd: 97,036`.
  - A small number isn't rounded to `0`: 0.00004 shows as such, not as `0` or `-0`.
  - Text, number and table answers are formatted only in `output/formatter.py`.
  - Offline tests cover a number, a text and a table answer.

### 13. Verified lane (PR #20)

- **Branch:** `feature/metrics-lane`
- **Goal:** three stored metrics answer without an LLM, labelled ✅, and Triage routes a
  question to one only when it asks for exactly that metric.
- **Closes:** "No Metrics lane and no ✅ label."
- **May touch:** `ask_data_bot/verified/`, `ask_data_bot/triage/` (the metric list and its
  check), `graph.py` (the Metrics node and branch), `main.py`, tests.
- **Out of scope:** parameters, more metrics, a SQL guardrail on the stored queries.
- **Done when:**
  - `total_users`, `total_revenue` and `revenue_last_month`, each one fixed SQL query, checked
    by hand against the database before it goes in (`revenue_last_month` gives $97,036).
  - They run on the read-only role through the Engine's connection; no question text reaches
    them.
  - Triage may recommend `verified` with a metric ID; the code accepts it only for an ID in
    the list, with that metric's table, and sends anything else to the exploratory lane.
  - Metrics returns the same lane result as the Engine, labelled ✅, with the stored query.
  - Offline tests with a fake database and a fake LLM cover each metric and the check.
  - You check by hand in the test channel that question 1 gets ✅ and $97,036.

### 14. Simple Engine checks (PR #21)

- **Branch:** `refactor/simple-engine-checks`
- **Goal:** the SQL guardrail keeps only the brakes in docs/MVP.md, and the code check and
  secret search go.
- **Closes:** "The Engine has the strict guardrail, the code check, the secret search" (the
  caps are in item 15).
- **May touch:** `ask_data_bot/engine/` (`guardrails.py`, `code_check.py` removed,
  `reasoner.py`, the schema files' rules), tests (`test_code_check.py` removed).
- **Out of scope:** the row cap and empty results (item 15), new tables, the sandbox.
- **Done when:**
  - Every query must be one SELECT on the tables Triage named, aggregates only (`*` only in
    `COUNT(*)`), IDs only counted in the output, no GROUP BY on a raw timestamp, no
    `CURRENT_DATE` or `NOW()`. Everything else is allowed, WITH and window functions included.
  - The rules added against an attacker in the item 4 reviews are gone.
  - No code check on the generated Python and no secret search in the answer.
  - The schema files have no "no joins, no WITH" left.
  - Offline tests cover each rule, plus a WITH and a window-function query passing.

### 15. No refusing caps (PR #22)

- **Branch:** `fix/engine-caps`
- **Goal:** a long table is cut instead of refused, and an empty result gets its own reply.
- **Closes:** "the 50-row / 3,000-character caps; C6 and C8 fail today, C7 may."
- **May touch:** `ask_data_bot/engine/reasoner.py`, `ask_data_bot/output/`, tests.
- **Out of scope:** charts, percentages.
- **Done when:**
  - A table over 100 rows is posted cut at 100, with "showing 100 of N rows"; no length cap
    that refuses. Widened in review: a result over 8,000 characters is cut too, with a note,
    since a reply over Slack's message limit isn't posted at all.
  - An empty result or a NaN replies "No data for that period."
  - PandasAI is told to answer as a number, text or table, never a chart.
  - An answer still needs at least one checked query that ran.
  - Offline tests cover the cut, the empty result and the NaN.

### 16. The public base tables (PR #23)

- **Branch:** `feature/all-tables`
- **Goal:** every `public` base table in the index can be asked about.
  Narrowed in the build (user's choice, 2026-12-14): first every index table but the excluded
  one; the marts and ml tables are now left out, as outside the assignment's scope (they
  overlapped with the base tables and caused the Q3 and Q4 misses in the hand check).
  Widened again (user's choice, 2026-12-14): Triage and the Engine read one file per table,
  so they can't drift; Q3 was refused because Triage never saw the `active_users` measure
  the Engine's file defined.
- **Closes:** "Only payments and users are in the bot" (the "one table per question, with no
  joins" part is in item 17).
- **May touch:** `ask_data_bot/engine/` (new schema files, `semantic_layer.py`),
  `ask_data_bot/triage/` (`V1_VIEWS`, the temporary rule for unloaded tables, the Router
  prompt), tests. Widened after the failed hand check: `graph.py`, to log the LLM's tables on
  a refusal (`llm_tables=`), so a refusal in code can be explained from the log. Widened
  again: `ask_data_bot/knowledge/` (the table files move there from `engine/schemas/`, and
  the copied `index.yaml` goes).
- **Out of scope:** joins (item 17), the marts and ml tables.
- **Done when:**
  - Hand-written schema files, from the Beam table files, for `public.sessions`,
    `public.subscriptions` and `public.trials`.
  - The Engine and Triage take the tables from one file per table in `knowledge/tables/`
    (summary, measures, columns and the PandasAI schema), not `V1_VIEWS` or `index.yaml`;
    Triage sees the measures and their definitions. The temporary rule for unloaded tables is gone.
  - The Router prompt asks for the fewest tables that hold the question.
  - Offline tests: every v1 table loads, every table file has the keys both sides read, and
    no marts or ml table reaches Triage or the Engine.
  - You check by hand in the test channel that questions 3 and 4 get answers.

### 17. Joins in the Engine (PR #24)

- **Branch:** `feature/engine-joins`
- **Goal:** a question can use several tables: the agent gets one dataframe per table Triage
  named, and the join keys, written into the table files from ai-analyst-start's index
  `joins` list.
- **Closes:** "one table per question, with no joins" and the Engine getting "one view".
- **May touch:** `ask_data_bot/engine/`, `ask_data_bot/triage/` (the temporary rule for
  several tables), `graph.py`, tests. Spelled out in the build: `ask_data_bot/knowledge/tables/`
  (the `joins` key, and the "Query only this table" rule), the Triage prompt (it sees the
  joins), and docs/MVP.md's Gaps and its C11 and C12 rows. Widened in review: the
  guardrail checks the join keys too (a cross join or a join on other columns gave wrong
  numbers), so MVP.md's guardrail list gains that rule.
  Hand check moved to Acceptance (user's choice, 2026-12-14).
- **Out of scope:** joins not in ai-analyst-start's index.
- **Done when:**
  - The Engine gets a list of tables and builds one dataframe each; the prompt gives the
    joins between them, from the table files.
  - The guardrail accepts a join over the tables Triage named and nothing else.
  - The temporary rule for several tables is gone.
  - Offline tests cover a two- and a three-table question with a fake PandasAI.
  - You check by hand in the test channel that revenue by region gets an answer (payments,
    subscriptions and users).
