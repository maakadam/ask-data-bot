# Decisions

Build choices with their reasons, grouped by component. Updated in the same PR as the change.
This file, PROJECT_CONTEXT.md and docs/MVP.md are the only sources for the design. Each entry
gives the decision and why; its backlog item (docs/BACKLOG.md) leads to the PR with the details.

## Orchestration
- **LangGraph as a plain graph: one state, a node per subsystem, conditional edges to END for early replies.** The code has the shape of the design diagram. The Metrics lane (item 13) came in as a new node and a branch after Triage; the retry and the clarify/confirm exits will too.
  Considered and dropped: plain Python functions (simpler now, a rewrite when the full design lands).
- **No checkpointer and no `interrupt`.** Memory is the Slack thread: each mention is a new run.
- **The graph takes its LLM, PandasAI and stored-query calls as functions (`triage_fn`, `engine_fn`, `metrics_fn`).** The smoke test runs the whole flow offline with fakes.
- **LangSmith off for now.** It would send questions and Slack user IDs to an outside service. The eval (item 22) doesn't need it either.

## Eval
- **The course's eval kit lives in `eval/`, copied without its git history, and calls the bot's code directly.** `ask_bot()` sends the question through the same graph the Slack app uses (`build_graph` in `main.py`, then `answer()`), so the eval scores the real bot, Intake to Output, with no Slack. The graph is built on the first question, not on import.
- **The eval asks in a made-up channel (`eval`), allowed only in the eval's graph.** The Intake channel check still runs; Slack's own allowlist is untouched.
- **`ask_bot()` returns the first message without its footer, and not the query.** The footer's date (2026-09-24) is in every answer, and the query's dates and literals would let a number check pass by accident. The "I read this as" line stays: it is part of the answer, so an expected number shouldn't be one the question itself holds.
- **The checks are the kit's own, simple ones, so every failure and every refusal pass is read by hand.** A refusal passes on a decline phrase anywhere, an assumption such as "emails are not available" included, even if the bot answered.
- **If the bot can't be built (a missing env var, the database down), the run stops before any question.** Otherwise each question would try again and a 0-of-20 run would be saved like a score.
- **First fix (item 22 step 3, issue #33): 12/20 → 15/20, none broken (`eval/runs/2026-12-14_14-09-03.json` → `2026-12-14_15-41-33.json`).** Every question needing `public.subscriptions` got "couldn't answer". The new Engine log reasons showed two causes: PandasAI refused any query with an SQL comment as malicious (churn, active paid subscriptions), and Triage left out the table that connects payments and users (US revenue). Fixed by taking comments out, adding the connecting tables in code, and saying the general SQL rules once. Top plan, US revenue and active paid subscriptions now pass. Annual churn now answers, but this run gave a wrong 0.000777 (expected 0.00835, which two hand runs got): still open.
- **Eval runs (`eval/runs/`) are committed.** They hold the questions and the bot's replies, which are aggregates only (no rows about single users), and they are the evidence for the baseline and after-fix scores. Each run is checked for personal data before it's committed; this is the one exception to "never commit query results" in AGENTS.md.

## Docs
- **The v1 scope is locked in docs/MVP.md, and changes only with the user's OK.** The build kept adding limits that narrowed what the bot could answer; one short file makes new scope something to argue in. PROJECT_CONTEXT.md keeps the full design.
- **v1's guardrails are brakes against the LLM's own mistakes, not hardening against an attacker.** Only the user and the graders ask. The read-only role, only the tables Triage named, and aggregates only stay, as simple checks. A rule that only stops a person getting round them, or a limit that narrows answers without protecting them, isn't added. This applies to every later review.
- **The design lives in this repo only: PROJECT_CONTEXT.md, docs/MVP.md and this file.** The earlier notes outside it have drifted from the build.
- **The build order lives in docs/BACKLOG.md: one item per PR, with its goal, what it may touch, what's out of scope and when it's done.** The reviewer checks the changed files against the intent, and scope creep shows up as a change outside "may touch".
  Considered and dropped: GitHub issues (a review of the local branch can't see them) and the local handover (not committed).
- **The v2 diagram is a PNG snapshot in `docs/`.** It shows the full design; redraw it if the design changes.

## Review
- **An independent review runs before the push on PRs that change `ask_data_bot/`, `tests/` or `scripts/`; docs-only PRs skip it.** Confirmed findings are fixed first; the rest are listed with the reason in the PR. The reviewer gets the backlog item, PROJECT_CONTEXT.md and docs/MVP.md, so it checks intent and scope, not just the diff. No code runs from a docs PR, and the human review covers the wording.
- **The review skips `poetry.lock` (`-diff` in `.gitattributes`); `poetry check --lock` runs before every push instead.** The lock file is generated and can't be checked by reading (68% of the PR #4 review's diff).

## Python
- **Python 3.11 only.** LangGraph 1.x and langchain-openai 1.x need 3.11 or newer, and PandasAI v3 stops at 3.11.
  Considered and dropped: 3.10 with LangGraph 0.6 (two major versions behind).

## Intake
- **Outside the allowed channels the bot posts nothing.** Development stays in the test channel.
- **No per-user allowlist: the channel allowlist is the only gate (item 9).** Anyone in the test channel can ask, graders included; a list of people would protect nothing. Adding one later is a small change to Intake and `make_graph`.

## Logging
- **Question ID, not answer ID.** It is made in Intake, so it tracks the whole flow, blocked and refused questions included.
- **A refused question's log line shows the tables the LLM named (`llm_tables=`), before any check (item 16).** Code drops the tables on a refusal, so the refusal couldn't be explained otherwise. Names only, never data: a name not shaped like `schema.table` is logged as `?`. An unknown table name (`UnknownTablesError`) is logged the same way.
- **The Engine's log line says why it gave no answer (`why=`: `error_response`, `no_query` or `chart_or_blank`), how many times the generated code ran (`tries=`) and what each failed run hit (`errors=`, item 22).** "Couldn't answer" hid three different cases, so the subscriptions failures (issue #33) could only be guessed at. An error is named by the guardrail rule it broke or by its type, never by its message: a database error can quote data.

## Slack
- **Socket Mode only, with Bolt.** No public URL is needed, so the bot runs from any machine. HTTP mode is out of scope for v1.
- **"Working on it…" is posted by streaming the graph (`stream_mode="updates"`), once Intake lets the question through.** The graph stays free of Slack calls, and the tests run it the same way.
  Considered and dropped: a callback passed into `make_graph` (Slack logic inside the graph).
- **Graders test the bot in the test channel while its owner runs it on their own machine (item 18).** The channel allowlist is the only gate, so an invite to the channel is all the access a grader needs. The README says how to ask, and that the bot only answers while it runs.
  Considered and dropped: hosting the bot (a server holding all its secrets; out of scope for v1).
- **Bolt acks the mention before the handler runs.** A slow answer never makes Slack resend the event.
- **A failed Slack post is logged, not raised; an unexpected graph error after "Working on it…" still posts the couldn't-answer reply.** The thread never stops at "Working on it…".
- **Every reply is edited into the "Working on it…" message, and is a new post if there is none or the edit fails (item 19, issue #38).** One message per question, so the thread holds the answer and its query only. Trade-off: an edit sends no notification; the "Working on it…" post already did.
- **Replies go out in Slack section blocks, built from the same text (`output/blocks.py`), with the text as the notification fallback.** A section holds at most 3,000 characters and an answer up to 8,000, so the text is cut at line ends, and a code block cut in two is closed in each part. The wording stays in `formatter.py`.

## Triage
- **v1 answers only from the five `public` base tables: payments, users, sessions, subscriptions and trials (item 16, the user's choice).** The marts and ml tables are outside the assignment's scope and overlapped with these: in the hand check, question 3 went to a marts table, and question 4 to `public.trials` and an ml table together. Nothing the test questions or the verified metrics use is lost.
  Replaces: every index table but one (docs/MVP.md before 2026-12-14).
- **One file per table in `ask_data_bot/knowledge/tables/`, read by both Triage and the Engine (`load_tables`, item 16).** Each is the table's PandasAI schema plus our own keys: `table`, `summary` (what Triage matches on), `measures` (name and definition), `rules` and `joins`. With one file, the measure Triage matches is the one the Engine defines. The summaries are ai-analyst-start's index descriptions, trimmed of what one table can't give.
  Replaces: a copy of ai-analyst-start's `index.yaml` for Triage, next to separate Engine schema files. The two drifted: Triage refused question 3 for lack of an `active_users` column that the Engine's file defined.
  Considered and dropped: showing Triage the Engine's shorter description (question 3 was refused again).
- **The Router sees each table's name, summary, measures, columns and joins, not the rules or golden queries.** The rules are for writing queries. The measure definitions let a question in a measure's terms match it (question 3, "active users"). The joins let it name the table that connects two others (payments → subscriptions → users).
- **The Router asks for the fewest tables that together hold what the question needs.** When several tables fit, "list every table" invited needless joins. A measure split by another table's column still names both, plus any table that connects them.
- **The prompt lists every v1 table in one list, and never says which topics v1 answers.** The model has no reason to bend a match toward a table the bot can answer from.
- **Table names are plain strings in the reply, and only names that start a line of the list are accepted.** With a fixed list, strict structured output made the model swap the table it matched for an allowed one (PR #8, question 3). Any other name, a column or a marts table included, ends in the couldn't-answer reply: the safer failure.
- **Matching notes the table files can't carry go in `V1_NOTES`, empty for now.** One line per known trap keeps a fix easy to read. With no notes, the prompt shows "(none)".
- **One LLM call returns the missing parts, tables, metric ID, assumptions, route (`exploratory`, `verified` or `refuse`), refusal reason and rewritten question; OpenAI structured output, `gpt-4.1-mini`, temperature 0.** The reply always has the right shape, the routing is repeatable, and the mini model is fast and cheap for a short classification.
- **The LLM recommends the route and code checks it (`check_route`, item 10); where they disagree, the safer side wins.** A refusal goes through with its reason; a non-empty `missing` list refuses; an unknown table name raises (couldn't answer); an answer with no tables is refused. The graph turns a failed call into the couldn't-answer reply, so every question gets a reply and a logged outcome. It trusts the router for the rest (item 21): the route is a fixed set of three, `check_metric` keeps verified only with a listed metric, and an empty rewrite falls back to the question.
  Replaces: code deciding the route from the tables alone (PR #9). With routing rules in the prompt, each fix moved another question.
  Considered and dropped: more rules and notes in the prompt (PR #8 showed it doesn't converge).
- **Triage first lists what no table holds (`missing`), and code refuses any reply where that list isn't empty (item 20).** Without it, the LLM matched question 5 (marketing channel) to `public.users` by reading signup device as a stand-in, even with the columns shown and a refusal example in the prompt. A normal reading of a word ("revenue means payments"), or a reading of a listed measure or column, goes under assumptions, never under missing. Trade-off: one more field the LLM can get wrong, toward refusing; the user kept this brake.
  Considered and dropped: a prompt note saying no table has marketing data (a fix for one question); letting the LLM's route win over `missing` (wrong numbers come back).
- **The prompt forbids stretching a word to fit a table; assumptions are only for words with more than one common meaning.** In the first manual test, question 5's assumption was the near match itself.
- **The verified route needs a metric ID from `METRICS` whose table is exactly the tables Triage named (`check_metric`, item 13); anything else goes to the exploratory lane.** 🔍 says "check before sharing" and ✅ doesn't, so a doubt goes to 🔍. The prompt lists the metrics, with three examples reworded from the test questions, so the hand checks test matching rather than memory.
- **A verified answer shows the metric's own fixed reading (`read_as`) and no assumptions.** The stored query never follows the LLM's rewrite: a wrong pick ("revenue in July") would otherwise show July next to August's number under ✅.
- **One refusal reply, "We don't have that data: {reason}", with no fixed suggestion (item 10).** The LLM's reason may say what we have instead, as question 5 expects. It names no table, since it goes to Slack.
  Replaces: a separate "not in the bot yet" reply, gone once all v1 tables and joins were in; a fixed suggestion sentence that offered near-random questions.
- **The prompts are Markdown files in `triage/prompts/`, filled with `str.format`.** The wording can be reviewed as plain text, apart from the code. They follow the course structure (Role, Objective, Rules, Output Contract), with the data in tags and a few made-up examples. The prompt has the analysis date and the last complete month; no dates go in the assumptions, since the footer states the date.
- **The question goes in the user message, inside `<question>` tags.** The rules stay apart from what the user typed.
- **Triage rewrites the question, and the Engine gets the rewrite, the tables and the assumptions (item 10).** Relative periods are made fixed, so the Engine never reads "last month" on its own, and the number follows the readings the reply shows ("I read this as: …"). With no rewrite, the Engine gets the user's own words.
- **The Router's free text (assumptions, refusal reason) reaches Slack escaped, with no other check.** It comes from the asker's own question, and every 🔍 answer says "check before sharing".
  Considered and dropped: dropping text with digits (it would drop good assumptions such as "signups in August 2026").

## Engine
- **PandasAI 3.0.0 with one dataset per v1 table, built from the table files (Triage, above).** The files are written from ai-analyst-start's table files (fixed course material). They hold no connection: the code adds the read-only login from env vars, in memory. Measures that need a join (missed renewals, `trial_day`) are left out.
  Considered and dropped: converting ai-analyst-start's files at startup (their measures asked for joins and golden queries v1 can't run); `pai.create` (it writes the database password to disk).
- **A question may use several tables: one dataframe per table Triage named, with their joins listed ahead of the question (item 17).** The joins are the four between the public tables in ai-analyst-start's index. Not PandasAI's `relations` key: it never reaches the LLM. Named tables with no join between them get "use one query per table", and one line warns that two tables joined to the same table repeat rows.
- **The Engine adds the tables needed to join the ones Triage named (item 22, issue #33).** The table files already hold the join graph; code finds the shortest chain of joins from each named table to the ones before it, so payments and users get subscriptions. Triage picked payments and users for "revenue from US users" (2 of 2 runs), and PandasAI can only query the tables it was given, so it answered without SQL and failed. The join path is the semantic layer's job, not the prompt's. The engine log shows what was added (`added=`).
  Considered and dropped: always giving the Engine all five tables (a bigger prompt, and the LLM may reach for the wrong table); a stronger Triage prompt rule (one already asks for connecting tables, and it missed); PandasAI views with the joins built in (only the paths we predict).
- **Bare table names, found through the read-only role's search_path (`public`).** PandasAI 3.0.0 quotes `public.payments` as one identifier, which Postgres can't find.
- **Every query PandasAI writes is checked in code before it runs (`engine/guardrails.py`, item 14), with only the brakes listed in docs/MVP.md, Engine.** Two real tables may be joined only on a listed key (item 17: a cross join gave plausible, wrong numbers). The outer SELECT may also read only WITH parts or subqueries that aggregate (a month-over-month `LAG`); an aggregate that is only a window's (`COUNT(*) OVER ()`) gives a value per row, so it doesn't count. A plain GROUP BY name is checked as the table column, as Postgres reads it. A blocked query goes back to PandasAI as an error it can retry twice. The read-only role is the backstop.
  Replaces: the strict guardrail of item 4, which also stopped a person trying to get rows out, and blocked answers v1 needs (WITH parts, window functions).
- **Short rules: the rules for every table are said once, with the question; a table file keeps only its own (item 22, issue #33).** Each file repeated the same join, aggregates, period and GROUP BY rules, so a three-table question got each of them three times, and the LLM restated them as SQL comments. The cutoff is one rule (count only what happened by the analysis date; a later end date is a scheduled end). Notes for people moved to their own `notes` key and aren't sent: the Engine answers with a number or a table, so it can't act on them. The Engine's own text for "revenue from US users" went from 4,415 to 3,018 characters. Measures are unchanged, except churn's denominator (below).
- **SQL comments are taken out of every query after the guardrail check, before PandasAI runs it (item 22, issue #33).** PandasAI 3.0.0's own check refuses any query with `--` or `/* */` as malicious, and its retry message doesn't say why, so the LLM sent the same comments three times. The subscriptions questions hit it every time (annual churn, active paid subscriptions: 4 of 4 runs): the LLM explains the table file's rules in comments. sqlglot writes the query back without them, read as PandasAI reads it (no dialect) so only the comments change; a query without comments is left as it is. The query in the reply is the one that ran.
  Considered and dropped: telling the LLM not to write comments (a prompt rule that may not hold).
- **Churn counts the same plans above and below the line (item 22, issue #33).** The denominator measure always counted monthly and annual plans and called itself "the denominator of every churn rate", so the annual churn rate for August 2026 came out as 0.000777 (annual churners over all paid subscriptions) in an eval run, not 0.00835. It now counts the paid plans asked about (both when the question names none), and the churn rate measure says both counts are on the same plans. A wording fix in the table file, not a note for that question. Live check after the change: 0.00835 from one query. The eval failed that question as a fraction until rates came as a percent (item 23).
- **The guardrail hooks a private PandasAI method (`Agent._execute_sql_query`), so pandasai is pinned to 3.0.0.** Every query from the generated code passes through it; a version bump needs the hook checked.
- **An answer needs at least one checked query that ran; no cap refuses it (item 15).** A number with no query behind it was made up by the code. Output cuts a table at 100 rows and any result at 8,000 characters (Slack drops a message over about 40,000; the limit is the user's choice). An empty result is "No data for that period." in the normal template. A chart is "couldn't answer", and PandasAI is told never to draw one.
- **The analysis date is one constant, 2026-09-24 (`ANALYSIS_DATE` in `config.py`), used by Triage, the Engine and Output.** The data is a fixed snapshot; without the date, "last month" would mean the real last month.
  Considered and dropped: looking up the latest date per table at startup (the tables end on different dates).
- **A fresh agent per question.** No memory between questions, the same as the rest of the bot.
- **PandasAI's log file, INFO logs and telemetry ping are off.** They would put questions and data in a file or in the bot's log.
- **No data in the LLM prompt: PandasAI's sample of each table is empty (the private `_head`, pinned).** The schema already gives the types and allowed values.
- **No check on the generated Python (item 14).** PandasAI runs its code with plain `exec` in the bot's process. The item 4 blocklist was got round four ways in one review, and it was hardening against an attacker, which v1 doesn't do. Accepted risk: someone in the test channel could steer the code into reading the bot's secrets. The later fix is PandasAI's Docker sandbox, after v1.
  Considered and dropped: dropping PandasAI's Python step so the LLM writes only SQL (a design change).
- **The Engine uses `gpt-4.1-mini` at temperature 0 through LiteLLM, the same as Triage.** Switch to a larger model if the test questions show wrong queries.

## Verified lane (Metrics)
- **Three stored metrics, each one fixed SQL query (`verified/metrics.py`, item 13): `total_users`, `total_revenue` and `revenue_last_month`.** Checked by hand: 31,165 users, $2,076,028 and $97,036 (test question 1). No LLM and no guardrail: only the metric ID reaches them, never the question. The result is labelled ✅, with the stored query below the answer.
- **The dates are written into the SQL, and a test ties them to `ANALYSIS_DATE`.** The query checked by hand is the text in the code.
  Considered and dropped: filling the dates in from `config.py` at startup.
- **The stored queries run on the Engine's connection (`execute_sql_query` on the metric's dataset, passed in from `main.py`).** One read-only login, and the tests use a fake database.
- **A result that isn't one finite number, or a failed query, is "couldn't answer".** With a fixed snapshot this shouldn't happen.

## Output
- **All reply text comes from templates in `output/formatter.py`, and text not from a template is escaped for Slack (`&`, `<`, `>`).** One place for the wording, and no LLM writes it. Slack reads `<...>` as a link or mention, even in code blocks.
- **Both lanes return the same result (`ok`, `label`, `result`, `query`, `tables`, `assumptions`), and Output has one answer template (item 12).** An unknown label gets the 🔍 line, so an answer is never shown as verified by mistake.
- **The lane returns the raw result, and Output turns it into text (item 7).** Thousands separators, and up to 4 decimals or 3 significant digits, so a small number never shows as 0. A single number keeps its column name only when it is the one cell of the one query that ran (`revenue_usd: 97,036`); a number worked out in Python shows bare.
  Considered and dropped: reading the name from the SQL alias (parsing the query for one label).
- **A rate shows as a percent: the Engine gives it ×100 in a column whose name ends in `_pct`, and Output adds `%` to such a column only (item 23, issue #34).** A fraction (0.5332) is easy to misread, and the eval counted every rate as a fail. Output can't tell a rate from any other number below 1, so the column name says it. One general SQL rule in the Engine's question, and the rate measures are named `trial_conversion_rate_pct` and `churn_rate_pct`, since the LLM names the column after the measure. Replaces "Percentages are out" in docs/MVP.md.
  Considered and dropped: multiplying every number below 1 by 100 in Output (an average of 0.4 sessions would become 40%).
- **The query follows the answer in the thread as an SQL snippet (`files_upload_v2`, `snippet_type="sql"`), only if the answer went out (item 19).** The answer stays short, Slack shows the snippet folded and highlighted, and a query with no answer above it would make no sense. If the upload fails (the app needs the `files:write` scope), the query is a text message, as before.
  Replaces: the query as a text message, always.
  Considered and dropped: a "Show query" button (Interactivity on, and a store of queries by question ID lost on every restart).
