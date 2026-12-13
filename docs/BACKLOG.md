# MVP backlog

The planned PRs from here to v1, in order. Each item gives a reviewer a scope to compare a PR
against: the goal, what the PR may touch, what it must not do, and when it's done.
PROJECT_CONTEXT.md is the full design and docs/MVP.md the v1 scope; this file is the build order.

How it's used:

- A PR description names its item ("Backlog: 2. Slack Bolt").
- The independent review gets the item, PROJECT_CONTEXT.md and docs/MVP.md along with the branch, and checks
  the changed files against them, not just the diff.
- If a PR needs to go past its item, update the item in the same PR and say why.
- When the PR is merged, move the item under Done, with its PR number, in the next PR.

Open items come first, in build order; finished ones are under Done at the end.

## 4. Engine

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

## 6. Acceptance

- **Branch:** `fix/...` per problem found.
- **Goal:** v1 is done (see "When v1 is done" in docs/MVP.md).
- **May touch:** whatever a failing test question points to, within v1 scope.
- **Done when:** you ask the five questions in `tests/test-questions.md` in the test channel
  and the replies match "When v1 is done" in docs/MVP.md.

## 7. Answer formatting in Output

- **Branch:** `refactor/output-formatting`
- **Goal:** the Engine returns the raw answer (a number or a table) and Output turns it into
  text, so all reply text is made in one place and the Metrics lane can reuse it later. Added
  in the item 4 walkthrough: numbers in a table showed unformatted (`97036.0`, `0.533171`)
  while a single number showed as `97,036`, without the name the query gave it
  (`revenue_usd`). Can go before Acceptance; it isn't needed for it.
- **May touch:** `EngineResult` and the state in `graph.py`, `ask_data_bot/output/`,
  `ask_data_bot/engine/reasoner.py` (`result_to_text` and `format_number` move out), tests.
- **Out of scope:** what counts as an aggregate (the row and length caps, NaN, charts, "no
  query ran"): that stays in the Engine. Percentages, charts, new reply templates.
- **Done when:**
  - Numbers get thousands separators everywhere, also in table cells.
  - A single number keeps its label from the query, for example `revenue_usd: 97,036`.
  - A small number isn't rounded to `0`: 0.00004 shows as such, not as `0` or `-0` (item 4
    review, F8).
  - Text, number and table answers are formatted only in `output/formatter.py`.
  - Offline tests cover a number, a text and a table answer.

## 8. PandasAI in a Docker sandbox (high priority)

- **Branch:** `feature/engine-sandbox`
- **Goal:** the code PandasAI generates runs in a container without the bot's secrets, files
  or network, so a question can't steer it into leaking them. Added after the item 4 reviews:
  the code check (`engine/code_check.py`) is a blocklist, and the re-review got round it four
  ways in one pass. High priority, but it may land after the MVP (see DECISIONS, Engine).
- **May touch:** `ask_data_bot/engine/`, `main.py`, `pyproject.toml` and `poetry.lock` (the
  PandasAI Docker sandbox package, after a confirm), the README (how to run with Docker),
  tests.
- **Out of scope:** dropping PandasAI's Python step (the LLM writing only SQL); the SQL
  guardrail and the checks on the answer stay.
- **Done when:**
  - Every generated code runs in the sandbox; the bot's env vars aren't visible in it.
  - The bot still answers questions 1 and 2 correctly (manual check).
  - Offline tests with a fake sandbox; no Docker in the test run.
  - Decide whether `code_check.py` stays as a first filter or goes.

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
