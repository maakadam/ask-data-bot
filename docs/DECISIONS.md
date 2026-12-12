# Decisions

Build choices with their reasons, grouped by component. Updated in the same PR as the change.
This file and PROJECT_CONTEXT.md are the only sources for the design.

## Orchestration
- **LangGraph as a plain graph: one state, a node per subsystem, conditional edges to END for early replies.** The code has the same shape as the design diagram and follows the pattern from data-analyst-agent. The Metrics lane, the retry and the clarify/confirm exits later become new nodes, not a rewrite.
  Considered and dropped: plain Python functions (simpler now, a rewrite when the full design lands).
- **No checkpointer and no `interrupt`.** Memory is the Slack thread (design decision): each mention is a new run, and a reply in the thread is a new run too.
- **The graph takes its LLM and PandasAI calls as functions (`triage_fn`, `engine_fn`).** The smoke test runs the whole flow offline with fakes.
- **LangSmith off for now.** It would send questions and Slack user IDs to an outside service. Revisit for evals after v1: the test questions are made up and the results are aggregates.

## Docs
- **The design lives in this repo only: PROJECT_CONTEXT.md and this file.** The earlier design notes outside the repo have drifted from the build (for example "answer ID"), so they are no longer referenced.
- **The build order lives in docs/BACKLOG.md: one item per PR, each with its goal, what it may touch, what's out of scope and when it's done.** A review of the diff alone can't tell whether a PR did what was planned. With the item, the reviewer checks the changed files against the intent, and scope creep shows up as a change outside "may touch".
  Considered and dropped: GitHub issues (outside the repo, so a review of the local branch can't see them) and the local handover (not committed).
- **The v2 diagram is a snapshot in `docs/`, as a PNG only.** It shows the full design; PROJECT_CONTEXT.md says what v1 builds. If the design changes, redraw it and replace the PNG.

## Review
- **An independent review runs before the push, on PRs that change `ask_data_bot/`, `tests/` or `scripts/`.** Confirmed findings are fixed before the human review; the rest are listed with the reason in the PR. The reviewer gets the backlog item and PROJECT_CONTEXT.md, so it checks intent and scope, not just the diff.
- **The review skips `poetry.lock` (`-diff` in `.gitattributes`); `poetry check --lock` runs before every push instead.** The PR #4 review spent 68% of its 2,460 diff lines on the lock file, which is generated and can't be checked by reading. `poetry check --lock` confirms it matches `pyproject.toml`.
- **Docs-only PRs skip the review.** No code runs from them; the human review covers the wording.

## Python
- **Python 3.11 only.** LangGraph 1.x and langchain-openai 1.x need 3.11 or newer, and PandasAI v3 stops at 3.11.
  Considered and dropped: keeping 3.10 with LangGraph 0.6 (two major versions behind, and it resolved to a langchain-core dev pre-release).

## Intake
- **Outside the allowed channels the bot posts nothing.** Development stays in the test channel, and a reply elsewhere would already be a post outside it.
- **No per-user allowlist in v1: the channel allowlist is the only gate.** Anyone in the test channel can ask, graders included, and keeping a list of people up to date would only get in the way. The user check stays in Intake, unused (`main.py` passes an empty set, which lets everyone ask), so it can be switched on later without a rewrite.

## Logging
- **Question ID, not answer ID.** It is created in Intake when the question arrives, so it tracks the whole flow, blocked and refused questions included.

## Slack
- **Socket Mode only, with Bolt.** No public URL is needed, so the bot runs from any machine. HTTP mode is out of scope for v1.
- **"Working on it…" is posted by streaming the graph (`stream_mode="updates"`), after the Intake step lets the question through.** The graph stays free of Slack calls and the tests run it the same way. Blocked questions get only their blocked reply, and outside the allowed channels nothing is posted.
  Considered and dropped: a callback passed into `make_graph` (Slack logic inside the graph).
- **Bolt acks the mention before the handler runs.** A slow answer never makes Slack resend the event.
- **A failed Slack post is logged under the question ID, not raised; an unexpected graph error after "working on it…" still posts the couldn't-answer reply.** The thread never stops at "working on it…" without a reply.

## Triage
- **A failed Triage call, an unknown route or an answer without a view ends the run with the couldn't-answer reply.** Every question gets a reply and a logged outcome, and routes from the full design (clarify, confirm) can't crash v1.
- **The knowledge index is `index.yaml` from ai-analyst-start, copied as-is into `ask_data_bot/knowledge/beam/`; which tables v1 answers from is set in code (`V1_VIEWS`).** One source of truth with the analyst project, where the file is generated and its descriptions were checked against the data. It is re-copied, never edited here. The Engine doesn't use the per-table files: it has its own PandasAI schema files (see Engine).
  Considered and dropped: a smaller v1 index written by hand (a second copy that would drift).
- **"Not in the bot yet" versus "we don't have that data" follows the index:** a table in the index but outside v1 is "not yet", no matching table is "no data". The split comes from the data we have, not from a hand-written list of topics. Questions that need two tables are "not yet" too, since v1 has no joins.
- **The Router sees only each table's name and description, not the measures, joins, golden queries or SQL conventions.** Those are for writing queries (the Engine); in a routing prompt they are noise, and the joins would suggest v1 can combine tables.
- **The Router uses OpenAI structured output (`with_structured_output` with a Pydantic model), `gpt-4.1-mini` at temperature 0.** The reply always has the right shape (tables and assumptions); temperature 0 keeps the routing repeatable; the mini model is fast and cheap for a short classification.
- **The LLM only matches the question to tables in the index; plain code decides the route** (`decide_route` in `triage/router.py`). No tables is "we don't have that data", two or more tables or one outside v1 is "not in the bot yet", one v1 table is an answer on that view, and a name outside the index raises (couldn't-answer reply). With the routing rules in the prompt (PR #8), each prompt fix moved another question: question 3 went to `public.users` as "users with an account", question 5 stayed "not yet" instead of "no data". Matching is one job the model does well; the rules are now code that tests can pin down.
  Considered and dropped: more rules and notes in the prompt (PR #8 showed that this doesn't converge).
- **The Router prompt lists every index table in one list, and never says which tables or topics v1 answers.** The model has no reason to bend a match toward a table the bot can answer from.
- **The model may return only the table names before the colon in the list, never a view or table named inside a description.** Two descriptions say to read a table "through the view `ml.…_latest`"; that name isn't in the index, so it would end in the couldn't-answer reply instead of "not in the bot yet" (found in the PR #9 review).
- **The prompt forbids stretching a word to make a table fit, and assumptions are only for words with more than one common meaning.** In the first manual test of this design, question 5 read "marketing channel" as "signup source or signup device" and was answered on `public.users`: the assumption was the near match. A general rule, not an example close to question 5, so the manual test still checks matching rather than memory.
- **Question 5 (marketing channel) is left failing in v1: no topic-specific note for it.** The rule above didn't fix it: the `public.users` description offers "signups" and "signup device", and with no columns in the descriptions the matcher can't see that no table has a marketing-channel split. A note naming marketing channels would be a semi hard-coded fix for one test question; the MVP doesn't have to pass every test case. The proper fix (for example giving the matcher each table's columns) is to be decided later. Because the bot answers it under the 🔍 label with the assumption listed, the user can see the near match.
  Considered and dropped: a `V1_NOTES` line saying no table has marketing channel, campaign or referral data.
- **Every refusal ends with one fixed sentence on what the bot can answer (`V1_SUGGESTION` in `triage/index.py`); the LLM writes no suggestion.** With the v1 table names in the suggestion instruction, a refusal offered a near-random question ("What was the total revenue last month?" for the weather). With the v1 topics in the instruction, the prompt told the matcher what v1 answers, which is the bias the routing-in-code design removes (PR #9 review). A fixed sentence is the same for every refusal and never names a table.
  Considered and dropped: the LLM picking the closest v1 topic (a tailored suggestion, at the cost of telling the matcher what v1 answers).
- **The table names are plain strings in the structured output, not a list of the known names.** With a fixed list, strict structured output let the model name only allowed tables, so a question it matched to `public.sessions` became an answer on `public.users` (PR #8, question 3). A misspelt name now costs a couldn't-answer reply, which is the safer failure.
- **Matching notes the copied index can't carry are hand-written in code (`V1_NOTES`), added to the Router prompt.** The first manual test matched "monthly churn rate" to `public.payments` alone, because the index's descriptions point churn there, but churn needs the plan from `public.subscriptions`. One line per known trap keeps the index untouched and the fix easy to read.
- **The Router prompts are Markdown files in `triage/prompts/` (`system.md`, `request.md`), filled with `str.format`.** The wording can be reviewed and changed without touching code, and a prompt change reads as plain text in the diff. The system prompt follows the course structure (Role, Objective, Rules, Output Contract), with the data in `<tables>` and `<notes>` tags and a few made-up examples, which help a mini model most. The prompt keeps dates out of Triage.
  Considered and dropped: keeping the prompt in `router.py` (the PR #8 choice, reversed in PR #9).
- **The question goes in the user message, inside `<question>` tags, never in the system prompt.** The rules stay apart from what the user typed, and the tags mark the question as data.
- **The Router's free text (assumptions) reaches Slack, escaped and under the 🔍 label, with no other check.** It comes from the asker's own question in their own thread, and every v1 answer already says "check before sharing". Revisit if replies in the test channel show numbers or off-topic text in it (the log doesn't hold this text).
  Considered and dropped: dropping text with digits (would also drop good assumptions such as "signups in August 2026").

## Engine
- **PandasAI 3.0.0 on one dataset per v1 view, from a hand-written PandasAI schema file (`engine/schemas/payments.yaml`, `users.yaml`).** Each file holds the columns, the v1 measures, rules and notes, written from ai-analyst-start's table files (commit 2aee4fe), which are fixed course material. Only what v1 can run is in them: no renewal or churn measures (they need public.subscriptions and a window function), no derived dimensions, joins or golden queries. So the prompt asks for nothing the guardrail blocks. The files hold no connection: the code adds the read-only login from env vars, in memory. Our own keys (`event_column`, `role: id`) sit in the same file; PandasAI ignores them.
  Considered and dropped: converting ai-analyst-start's table files at startup (more code, and their measures and conventions asked for joins and golden queries v1 can't run); `pai.create`, which writes `datasets/.../schema.yaml` to disk with the database password in it.
- **Every query PandasAI writes is checked in code before it runs (`engine/guardrails.py`).** It must be one SELECT on the one view, with no WITH, no window functions and no functions sqlglot doesn't know. The only aggregates are COUNT, SUM, AVG, MIN and MAX, and the only names are the view's columns and the query's own aliases. Every selected column must be an aggregate or a GROUP BY key, `*` is allowed only in `COUNT(*)`, ID columns (`role: id`, such as `subscription_id`) only inside COUNT, and `CURRENT_DATE`/`NOW()` not at all (the analysis date is given with the question). The walkthrough of item 4 got row-level data past the earlier version with `STRING_AGG` and a table alias used as a whole row (`MIN(u::text)`). A blocked query goes back to PandasAI as an error it can retry; after two retries the reply is "couldn't answer". The read-only role is the backstop, and PandasAI's own check (SELECT only, keyword blocklist) also runs. The independent review of item 4 broke the first, looser version (one aggregate anywhere in the query) with a subquery, `p.*` with a window function, a CTE named like another table and `query_to_xml`.
  Considered and dropped: letting any aggregate touch IDs (ARRAY_AGG(user_id) would list them); CTEs (their names can hide another table, and v1 questions don't need them); blocking only table aliases as column names (a blocklist, which is what failed).
- **An answer is posted only if at least one checked query ran, and only if it is short.** A number the generated code made up has no query behind it. More than 50 rows or text lines, more than 3,000 characters (text or table), or a NaN (an empty period) is "couldn't answer", not a reply.
- **The guardrail hooks a private PandasAI method (`Agent._execute_sql_query`), so pandasai is pinned to 3.0.0.** It is the one place every query from the generated code passes through. A version bump needs this hook checked.
- **The analysis date is looked up in code once per view at startup, with a fixed query (`MAX(<event date>)::date` on the view).** The data is a fixed snapshot, so it doesn't change while the bot runs (after a refresh, restart the bot), and a bad database login stops the bot at startup. It goes ahead of the question with the last complete month, and into the assumptions. With no date given, "last month" would mean November 2026, and the data ends on 2026-09-24.
- **A fresh agent per question.** No memory between questions or threads, the same as the rest of the bot.
- **PandasAI's log file, its INFO logs and its telemetry ping are off.** `save_logs` would write `pandasai.log` with questions and data, and its INFO lines (the question and the generated code) would reach the bot's log, which holds only steps and decisions; its logger is set to WARNING. The import-time ping sends only the version and OS, but turning it off costs one line (`SCARF_NO_ANALYTICS` in `engine/__init__.py`, and in `tests/conftest.py` so the tests stay offline).
- **No data in the LLM prompt: PandasAI's sample of the view is empty.** PandasAI puts the first 5 rows of the view in every prompt; the Engine gives it an empty sample with only the column names (a private attribute, `_head`, pinned with pandasai 3.0.0). The schema already gives the types and allowed values, and it saves a database query.
- **Known and accepted for v1:** PandasAI runs the generated Python with `exec`, without a sandbox. The read-only role and the SQL guardrail limit what that code can reach through PandasAI. Revisit after v1.
- **The Engine uses `gpt-4.1-mini` at temperature 0 through LiteLLM**, the same as Triage. Switch to a larger model if the test questions show wrong queries.

## Output
- **Text that doesn't come from a template is escaped for Slack (`&`, `<`, `>`).** Slack reads `<...>` as a link or mention even in code blocks: SQL with `<` would show garbled, and data could ping a channel.
- **Every reply text, early replies included, comes from templates in `output/formatter.py`.** One place for the wording, and no LLM writes any of it.
