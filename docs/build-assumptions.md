# Build assumptions

One line each: assumptions not covered by the prompt or docs. Decisions with their reasons are in docs/DECISIONS.md.

## Slack and Intake
- SLACK_SIGNING_SECRET is set and checked by `scripts/check_credentials.py` because the course asks for it. Socket Mode doesn't use it; it is there in case the bot moves to an HTTP endpoint.
- Questions over 500 characters are blocked. No limit was given; 500 fits any real question.
- The question ID is the first 12 hex characters of a UUID4: short enough to quote, unique enough for the log.
- The allowed channels come from `SLACK_ALLOWED_CHANNELS`, as comma-separated Slack channel IDs.
- The thread to reply in is the message's `thread_ts`, or its `ts` if it starts a new thread.
- No check for a mention that Slack delivers twice (for example after a Socket Mode reconnect): it is rare, and the thread would only get a second answer.
- Intake doesn't keep the asker's Slack user ID: nothing reads it.
- Log lines hold the step, decision and short fields only (route, tables, metric, error type), never the question text, the rewrite, the reasons or the results.
- The README calls the bot `@ask-data-bot` and says to use the name it shows in the channel, since the Slack app's display name isn't in the repo.

## Dependencies and settings
- `slack_sdk` and `sqlglot` are imported directly without being listed in `pyproject.toml`: slack-bolt is built on the first, and pandasai pins the second.
- Both models are `gpt-4.1-mini`, set in `main.py` (`TRIAGE_MODEL`, `ENGINE_MODEL`) rather than env vars. Triage: 30-second timeout, 2 retries. Engine: 60-second timeout, PandasAI's `max_retries` at 2 (default 3), to keep replies fast.
- PandasAI creates an empty `exports/charts/` folder when an agent starts; it is in `.gitignore`.

## Triage
- The v1 tables are the files in `knowledge/tables/`, in file-name order.
- A table name from the LLM must match a v1 table exactly (no trimming or case fixes); a name given twice counts once.
- The prompt files are read once when the Router is built, so a missing file stops the bot at startup, not on the first question.
- The prompt examples are made up; the ones near a test question are reworded from it, so the hand checks test matching, not memory. The Germany example became "signups from the US", because the `country` column's description says a single country can't be answered.
- Each table shows its measures as `  - name: definition` under `  Measures:`, then its columns as name and description only (no type or `role`).
- `check_route` ignores blank entries in `missing`, and checks `missing` before the table names, so a reply with a gap and an unknown table is a refusal, not the couldn't-answer reply.
- The refusal reason is asked for as a lower-case phrase that follows "We don't have that data: ", and is trimmed.
- A verified route whose check fails goes to the exploratory lane with the tables and rewrite Triage gave.

## Table files
- Written from ai-analyst-start at commit c2e71f5 (the index's commit, 2aee4fe, differs only by a note in trials.yaml, which is in the file).
- Each `summary` is the table's `index.yaml` description, trimmed only of what one table can't give; the rest is word for word, users' "break any metric down by region" included.
- Three description sentences became named measures (`churn_rate_pct`, `active_subscriptions`, `trial_conversion_rate_pct`), so Triage sees them; the names are ours. `active_subscriptions` counts `subscription_id` and compares with the day after, since `start_date` has a time of day.
- Left out: subscriptions' `tenure_band` (its period start is filled in per query) and the note on 235 paid subscriptions with no payments (a count on payments alone never includes them).
- Churn's denominator counts the paid plans the question asks about, not always monthly and annual, so an annual churn rate compares annual with annual (issue #33: an annual-only numerator over all paid plans gave ~1/10 of the rate). The LLM is trusted to read "the plans asked about".
- Each join is written in the file of its `from` table, with the index's kind (`many_to_one`, `one_to_one`).
- The users' Engine description says it breaks any metric down by region or signup device through the joins.

## Engine and SQL guardrail
- "Aggregates only" and "IDs only counted in the output" are about the outer SELECT, which is what reaches the reply. Inner queries may return rows and use IDs. An ID or timestamp renamed in an inner query isn't followed (only a deliberate trick does that).
- "No GROUP BY on a raw timestamp" blocks only a key that is the timestamp column itself (by name, alias or position) in the outer GROUP BY; any truncation, a cast, `EXTRACT` or `TO_CHAR` passes.
- A join key in `ON` must name its table or alias on both sides (`u.user_id = s.user_id`); a bare `user_id` can't be checked, so the join is blocked and PandasAI retries with the keys in the error.
- A GROUP BY key and a selected column are the same when their names match and their tables match or one has none (`u.country` and `country`).
- The Engine links each table Triage named to the ones before it by the shortest chain of joins (ties broken by table name) and adds the tables on it. A table no chain reaches stays on its own: the question then says to use one query per table, and the guardrail blocks any join to it. The added tables' joins are allowed, not required, so the LLM may still run one query per table. "Based on" lists Triage's tables and only the added ones a query read. Two tables that both join a third with several rows per key (sessions and payments through users) can repeat rows if joined in one query; only the prompt's line warns about it, no check (as for any join Triage names itself).
- PandasAI is told "never a chart or plot" in a line before the question: PandasAI 3.0's `output_type` takes only one type.
- A chart result is couldn't answer: v1 replies are text only.
- A table result whose labels are in its index (a pandas groupby) gets them back as columns.
- Only a blank text from PandasAI counts as a blank answer; a table whose header and cells are all empty strings gets an answer with an empty result.
- Comments are taken out only when the query has `--` or `/*`, read without a dialect as PandasAI reads it, so its functions stay as written. A `--` inside a string literal still gets the query refused by PandasAI's own check (no v1 question needs one).
- The Engine's log line names each failed run's error by the guardrail rule it broke or by its type, never by its message (a database error can quote data). Only errors from running the generated code are counted; one from reading the result's type shows as the step's own error when it is the last.

## Verified lane
- `total_users` counts distinct `user_id` in `public.users` (all accounts ever created, the same as the row count); `total_revenue` sums `amount_usd` of payments before 2026-09-25, the day after the analysis date. The spec gave only "all user accounts" and "all revenue to the analysis date".

## Output
- The label in the lane result is the emoji alone (`"🔍"` or `"✅"`); Output maps it to the label line.
- "I read this as:" is followed by the rewrite on the same line; a blank line separates it from the result, as before "Based on:".
- "Based on" lists the tables the lane returned, each in code format. The query message shows the SQL with PandasAI's table names (`payments`); several queries are joined with `;`. It is an SQL snippet named `query.sql`, titled "Query", logged as `kind=query decision=uploaded`; if the upload fails, a text message ("*Query:*" on its own line, then a code block). Skipped when the query is empty.
- A table cut between two section blocks shows its header in the first part only.
- A failed edit, post or snippet upload falls back on any error, a timeout included, so a call that reached Slack before timing out can show the reply or the query twice. Rare, and better than a thread that stops at "Working on it…".
- The analysis date is in the footer of answers only, not of the couldn't-answer reply, which has no data to date.
- Numbers: zero never shows as `-0`. A rate gets `%` only in a column whose name ends in `_pct`; the LLM is trusted to multiply by 100 and name it so. A rate without it shows as a fraction, and a bare number (worked out in Python) never gets `%`.
- Table cells: booleans and text as they are, a date with no time without it (2026-08-01), a list as it is, an empty cell (NaN or None) blank, and every number with thousands separators, a year in a number column too (2,026).
- A one-cell table shows as `name: value`, unless its column has no name (a pandas Series gives `0`); it counts as text for the cut.
- A table whose cells are all empty (a SUM over a period with no rows gives NULL) is an empty period, like a NaN or no rows: "No data for that period.", also for a question with no period. A table with some empty cells is data.
- The cut note reads "_Showing 100 of 1,234 rows._", in italics under the table's code block. A result over 8,000 characters is cut at a line end (one line longer than that is cut mid-line); escaping for Slack after the cut can add a few characters.

## Eval
- The eval's fake Slack event has the question as its text, the channel `eval` and `ts` `"0"`: the graph needs a channel and a thread, and nothing is posted.
- `ask_bot()` returns `""` when the graph has no reply to post (Intake posts nothing for some blocked messages), so the eval counts it as a fail instead of crashing.
