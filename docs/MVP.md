# MVP spec

What v1 (the MVP) does and doesn't do. This file sets the v1 scope; PROJECT_CONTEXT.md
gives the full design and the reasons behind it, and docs/DECISIONS.md the build choices.
Where they disagree about v1, this file wins.

**Change rule:** the v1 scope changes only by editing this file, with the user's OK, in a PR
of its own or in the PR that needs the change. Anything not listed under "In" is out.

**Status:** Settled: the goal, threat model, scope, user stories and every stage (Intake,
Triage, Engine, Metrics, Output).

## Goal

An end-to-end working bot: a question asked in the Slack test channel gets an answer or an
honest refusal in its thread. It may be slow or rough, and we may have to run it by hand,
but every part of the flow works. Later versions add parts to the same flow; they don't
get better by removing limits that v1 put in.

## Scope

| Part | v1 |
|---|---|
| Flow | Intake → Triage → Engine **or** Metrics → Output |
| Triage paths | Answer or refuse ("we don't have that data") |
| Exploratory lane (Engine) | PandasAI on the tables Triage picks, joins included, no confirm step. Labelled 🔍 |
| Verified lane (Metrics) | Three stored metrics (total users, total revenue, revenue last month), no parameters, no LLM. Labelled ✅ |
| Data | Every table in the knowledge index (`index.yaml`), except the one it marks excluded |
| Thread context | Not used |

**Analysis date:** one date for the whole bot, hard-coded as 2026-09-24, the last day of
the data snapshot. "Today", "this month" and "last month" are read from it, never from the
real date; the last complete month is August 2026. Triage, the Engine and Metrics all use
it, and every answer states it in its footer. The data is a fixed snapshot, so the date
only changes if the data does. (A per-table lookup doesn't work across all tables:
`public.sessions` runs two days past it, and `ml.churn_snapshot` holds one snapshot from
2026-04-30.)

The tables: `public.payments`, `public.users`, `public.sessions`, `public.subscriptions`,
`public.trials`, `marts.user_activity_metrics`, `ml.churn_snapshot` and
`ml.trial_snapshot` (the last two read through their `_latest` views, as the index says).

## When v1 is done

From the five questions in [tests/test-questions.md](../tests/test-questions.md):

- Question 1 gets the correct answer from the verified lane, labelled ✅.
- Questions 2, 3 and 4 get correct answers from the exploratory lane, labelled 🔍.
- Question 5 is refused with "we don't have that data".

Question 1 tests the verified lane: that Triage picks the right metric, and the stored
query. Questions 2 to 4 test PandasAI.

The manual acceptance test is these five questions only. The eval set (after v1) adds
near-miss checks for the verified lane, so a Triage that sends every revenue question to
the metric can't pass:

- "What was revenue by payment method last month?" goes to 🔍, not ✅.
- "How much revenue did we make in July 2026?" goes to 🔍 (another period).
- "How many users do we have?" gets ✅ (`total_users`).

## Who tests it, and which guardrails that needs

Only the user and the course graders ask questions, in the test channel. Nobody is trying
to break the bot.

- **Kept: brakes against the LLM's own mistakes.** Read-only database role, only the tables
  in the knowledge index, aggregates only (no single rows or personal data in a reply).
  Simple checks, enough to stop an LLM that writes `SELECT *` by accident.
- **Dropped: hardening against an attacker.** No more rules written to stop a person who
  is trying to get round the checks. A limit that narrows what the bot can answer, without
  protecting one of the brakes above, is not added.

## User stories

"Today" is what the bot did in the manual Slack tests, or what the code does where it
wasn't tested.

### The bot can

| # | Story | Today |
|---|---|---|
| C1 | As a PM, I ask how much revenue we made last month, our total revenue or how many users we have, and get a ✅ verified number. | Last month works, but as 🔍 (Q1); totals not tested |
| C2 | As a marketer, I ask how many people signed up in a month, split by device or region, and get a small table. | Works for device (Q2); region not tested |
| C3 | As an analyst, I ask for revenue by payment method in a month, and get a small table. | Works |
| C4 | As a PM, I ask how many subscriptions paid in a period. | Not tested |
| C5 | As an analyst, I ask for revenue or signups per month over a year, and get a table of up to 12 rows. | Not tested |
| C6 | As an analyst, I ask for signups per day over a quarter (about 90 rows), and get the table. | Blocked: 50-row cap |
| C7 | As an analyst, I ask for each payment method's share of revenue. | Not tested; may hit the window-function ban |
| C8 | As a PM, I ask about a period with no data (for example 2024), and am told there is no data for it. | "Couldn't answer" instead |
| C9 | As a PM, I ask how many active users we had last month. | "Not in the bot yet" (Q3) |
| C10 | As a PM, I ask for our trial-to-paid conversion rate, counting only trials that have ended. | "Not in the bot yet" (Q4) |
| C11 | As an analyst, I ask about subscriptions, plans or churn. | "Not in the bot yet" |
| C12 | As a marketer, I ask for revenue by region, which needs two tables (a join). | "Not in the bot yet" |
| C13 | Every answer says which tables it used and what it assumed, is labelled ✅ (verified lane) or 🔍 "check before sharing" (exploratory lane), and is followed by its query in the thread. | Works for 🔍, with the query in the answer |
| C14 | As a PM, I see how the bot read my question ("I read this as: …"), so I can tell if it misunderstood me. | Not built |

### The bot can't, and says so

| # | Story | Reply | Today |
|---|---|---|---|
| N1 | Questions about data we don't have (marketing channel, the weather). | "We don't have that data", with a short reason | Works for marketing channel (Q5), with a reason since item 20 (checked by hand 2026-12-14); weather refused, last checked before refusals had reasons (item 10) |
| N2 | A list of single users or payments. | No rows are posted | Works (aggregates only) |

### Out of v1 (not built, no special reply)

- Follow-up questions in a thread: each mention is read on its own, so "and in July?"
  doesn't use the earlier question.
- Verified metrics other than the three above. Asking back, or the user confirming the
  rewritten question before it runs.
- Charts. The first addition after v1: our own fixed code (no LLM) draws a simple chart
  from the result table, posted with the table.
- Changing any data.

## Stretch goal

Not needed for v1, and it never holds up acceptance. It may be added as the last build item
before acceptance, if the user decides to.

- **Block Kit replies:** the answer laid out in Slack blocks, with a "Show query" button
  (Interactivity on in the Slack app) in place of the second message. Long tables need
  splitting: a section block holds at most 3,000 characters.

## Stages

### Intake

- **In:** the bot answers mentions in the allowed channels only (`SLACK_ALLOWED_CHANNELS`)
  and stays silent elsewhere. It blocks empty questions and questions over 500 characters,
  each with a fixed reply. A question ID ties every log line of a question together.
  "Working on it…" is posted once a question gets through.
- **Out:** a per-user allowlist (removed from the code: it was switched off and protected
  nothing). Thread context and follow-ups.

### Triage

- **In (from Scope):** matches the question to the tables in the index, and says whether it
  asks for exactly one of the verified metrics (see Metrics). "Revenue last month" matches
  whether it is asked as "last month" or as "August 2026". A question with a split, another
  period or any other change goes to the exploratory lane, not the metric.
- **The LLM recommends, the code checks.** One LLM call returns the tables, the
  assumptions, which verified metric the question is (if any), and a recommended route
  (answer or refuse, with a short reason for a refusal). The code doesn't decide the route;
  it checks the recommendation against the brakes: table names must be in the index, an
  answer needs at least one table, and "verified" holds only for a metric ID in the list,
  with that metric's table. When they disagree, the safer side wins: an answer without tables is
  refused, and a verified route that fails the check goes to the exploratory lane.
- **Triage rewrites the question.** The same LLM call restates the question precisely: the
  measure, the tables' terms and any split spelled out, and relative periods turned into
  fixed ones from the analysis date ("last month" becomes "August 2026"). The Engine gets
  the rewritten question, and the
  reply shows it ("I read this as: …"). The full design's confirm step (the user OKs the
  rewrite first) is out of v1; it can be added later without changing the handoff.
- **A refusal says why.** The LLM gives a short reason in the same call, and the reply
  shows it, escaped for Slack. Without a reason, the reply is a fixed "We don't have that
  data."
- **One handoff for every route.** Triage passes on the same fields whatever the route:

  | Field | Exploratory (🔍) | Verified (✅) | Refuse |
  |---|---|---|---|
  | `question_id` | ✓ | ✓ | ✓ |
  | `question`: the user's words, unchanged | ✓ | ✓ | ✓ |
  | `rewritten_question` | ✓, given to the Engine | ✓, shown only | empty |
  | `route`: `exploratory`, `verified` or `refuse` | ✓ | ✓ | ✓ |
  | `tables`: names from the index, checked | one or more | the metric's table | empty |
  | `metric`: an ID from a fixed list in code | empty | for example `revenue_last_month` | empty |
  | `assumptions`: how unclear words were read | ✓, also given to the Engine | ✓ | empty |
  | `reason`: why it was refused | empty | empty | ✓ |

  The Engine gets the rewritten question, the tables and the assumptions, so the number
  follows the readings the reply shows. Metrics reads only `metric`: no question text
  reaches its query.
- **The Engine gets only the tables Triage named.** A focused prompt; a missed table ends
  in "couldn't answer", which shows in testing, rather than a wrong table giving a wrong
  number nobody notices.
- **Triage sees each table's columns.** Name and one-line description per column, read from
  the Engine's schema files, next to the table descriptions from the index. The LLM can then
  see that no table has, for example, a marketing-channel column (Q5), and rewrite
  questions in the tables' own terms. The columns alone didn't stop Q5 being answered
  with signup device as a stand-in, so the LLM also lists the parts of the question no
  table holds (`missing`), and code refuses any reply where that list isn't empty (item 20).
- **No hand-written matching notes to start with.** The churn note is dropped: it
  contradicted the index, and was only there while subscriptions was outside v1. The empty
  notes list stays for traps found in testing.
- **No fixed suggestion after a refusal.** The refusal reason may say what we have
  instead, as test question 5 expects ("signups by region or signup device").
- **The `_latest` views count as their tables.** A table name from the LLM may also be
  the `_latest` view the index tells it to read (`ml.churn_snapshot_latest`,
  `ml.trial_snapshot_latest`), so a question we can answer isn't lost to a name check.

### Engine

- **In:** PandasAI 3.0.0 with gpt-4.1-mini (the model the course uses) on the tables
  Triage named, joins included: the agent gets one dataframe per table, and the join keys
  come from the index's `joins` list. A fresh agent per question. It gets the rewritten
  question, Triage's assumptions and the analysis date, and returns the lane result (🔍).
- **Schema files for every table.** One hand-written PandasAI schema file per table, as
  for payments and users today: columns, ID and date columns, measures and notes, from the
  Beam table files. Their rules match the guardrail below (no "no joins, no WITH" left in
  them). Q3 and Q4 are only as good as these files.
- **Brakes kept:**
  - The read-only database role.
  - No rows in the LLM prompt (PandasAI's sample of each table stays empty).
  - An answer only if at least one checked query ran: a number the generated code made up
    has no query behind it.
- **The SQL guardrail, simple.** Every query PandasAI writes must be:
  - one SELECT, on the tables Triage named only;
  - aggregates only: every output column is an aggregate or a GROUP BY key, and `*` only
    in `COUNT(*)`;
  - IDs only counted in the output; in `JOIN … ON` and `WHERE` they may be used freely;
  - no GROUP BY on a raw timestamp (any truncation or a cast to date is fine, hours
    included);
  - no `CURRENT_DATE` or `NOW()`: the analysis date is given.

  Everything else is allowed: WITH, window functions, any aggregate or function. The rules
  added against an attacker in the item 4 reviews are dropped (ROLLUP, column renames in a
  table alias, aggregates glued from a subquery, a table used as a row, date words inside
  strings, TO_CHAR).
- **No code check and no sandbox.** The blocklist on PandasAI's generated Python
  (`engine/code_check.py`) and the search for secrets in the answer go; the Docker sandbox
  (backlog item 8) is out of v1. Accepted risk: someone in the test channel who tries can
  steer the generated code into reading the bot's secrets. Only the user and the graders
  ask, and the sandbox is the later fix.
- **No caps that refuse an answer.**
  - A table longer than 100 rows is posted cut at 100, with "showing 100 of N rows".
  - An empty result or a NaN gets its own reply: "No data for that period."
  - PandasAI is told to answer as a number, text or table, never a chart.

### Metrics

- **In:** three stored metrics, each one fixed SQL query written by hand and checked
  against the database before it goes in:

  | Metric ID | What it is | Table |
  |---|---|---|
  | `total_users` | All user accounts | `public.users` |
  | `total_revenue` | All revenue to the analysis date | `public.payments` |
  | `revenue_last_month` | Revenue in the last complete month (August 2026; $97,036, test question 1) | `public.payments` |

- **No LLM and no SQL guardrail.** The guardrail is for queries an LLM writes; these are
  ours, checked, and run on the read-only role through the same connection as the Engine.
  The question text never reaches them.
- **Returns the lane result** with the label ✅ and the stored query as `query`.
- **Out:** parameters (another month, a split), more metrics. A question that needs them goes
  to the exploratory lane.

### Output

- **One result shape for both lanes.** The Engine and Metrics return the same fields, so
  Output has one answer template and doesn't need to know which lane ran:

  | Field | Exploratory (🔍) | Verified (✅) |
  |---|---|---|
  | `ok`: False when the lane couldn't answer | ✓ | ✓ |
  | `label`: ✅ or 🔍, set by the lane | 🔍 | ✅ |
  | `result`: the answer | ✓ | ✓ |
  | `query`: the SQL that ran | as PandasAI wrote it | the stored query |
  | `tables`: the tables the query used | ✓ | the metric's table |
  | `assumptions`: the lane's own readings | ✓ | ✓ |

  Output fills the template from the Triage handoff (question ID, rewritten question,
  Triage's assumptions) and this result.
- **The answer, top to bottom:**
  1. The label: "✅ *Verified:* from a checked, stored query." or "🔍 *Check before
     sharing:* the AI wrote this query from your question."
  2. "I read this as: …" (the rewritten question).
  3. The result.
  4. "Based on:" the tables.
  5. The assumptions, if any.
  6. A short footer: "Data up to 2026-09-24 · Question ID: …". The analysis date is here
     instead of a line in the assumptions on every answer.

  The query follows as a second message in the same thread ("Query:" and the SQL in a
  code block), so the answer stays short and the query is one glance away.
- **Numbers, a small version of backlog item 7:** thousands separators everywhere, table
  cells included; a single number keeps its label from the query (`revenue_usd: 97,036`);
  a small number isn't rounded to 0. Percentages are out.
- **Other replies:**
  - Refusal: "We don't have that data: {reason}", or without a reason "We don't have
    that data."
  - "No data for that period." for an empty result.
  - A table cut at 100 rows says "showing 100 of N rows".
  - Couldn't answer: "I couldn't answer this. Try rephrasing, or ask the analytics team."
- **Unchanged:** the blocked replies, "Working on it…", escaping text for Slack, plain
  Slack text.
- **Out:** the runtime assumptions list (PROJECT_CONTEXT, Key inputs and outputs). The
  assumptions show in each reply; tracking which ones keep coming back is left to the eval
  traces after v1.

## Gaps between this spec and the build

- Only payments and users are in the bot, one table per question, with no joins.
- No Metrics lane and no ✅ label.
- Triage's code decides the route, there is no rewritten question or refusal reason, and
  the Engine gets only the question and one view. Output assumes every answer is 🔍.
- The Engine has the strict guardrail, the code check, the secret search and the
  50-row / 3,000-character caps; C6 and C8 fail today, C7 may.
- docs/DECISIONS.md still describes the v1 build as it is (`V1_VIEWS`, two tables are "not
  in the bot yet", no joins). Each entry is updated in the PR that changes that code.
