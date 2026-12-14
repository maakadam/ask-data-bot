# MVP spec

What v1 (the MVP) does and doesn't do. PROJECT_CONTEXT.md gives the full design, and
docs/DECISIONS.md the build choices and their reasons. Where they disagree about v1, this file
wins.

**Change rule:** the v1 scope changes only by editing this file, with the user's OK, in a PR
of its own or in the PR that needs the change. Anything not listed under "In" is out.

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
| Exploratory lane (Engine) | PandasAI on the tables Triage picks and the tables that connect them, joins included, no confirm step. Labelled 🔍 |
| Verified lane (Metrics) | Three stored metrics (total users, total revenue, revenue last month), no parameters, no LLM. Labelled ✅ |
| Data | The five `public` base tables: `payments`, `users`, `sessions`, `subscriptions` and `trials`, one file each in `knowledge/tables/`, read by Triage and the Engine. The marts and ml tables are out of scope |
| Thread context | Not used |

**Analysis date:** one date for the whole bot, hard-coded as 2026-09-24, the last day of
the data snapshot. "Today", "this month" and "last month" are read from it, never from the
real date; the last complete month is August 2026. Triage, the Engine and Metrics all use
it, and every answer states it in its footer.

## When v1 is done

From the five questions in [tests/test-questions.md](../tests/test-questions.md):

- Question 1 gets the correct answer from the verified lane, labelled ✅.
- Questions 2, 3 and 4 get correct answers from the exploratory lane, labelled 🔍.
- Question 5 is refused with "we don't have that data".

The manual acceptance test is these five questions only. The eval set (after v1) adds
near-miss checks for the verified lane, so a Triage that sends every revenue question to
the metric can't pass:

- "What was revenue by payment method last month?" goes to 🔍, not ✅.
- "How much revenue did we make in July 2026?" goes to 🔍 (another period).
- "How many users do we have?" gets ✅ (`total_users`).

## Who tests it, and which guardrails that needs

Only the user and the course graders ask questions, in the test channel. Nobody is trying
to break the bot.

- **Kept: brakes against the LLM's own mistakes.** Read-only database role, only the v1 tables
  from the table files, aggregates only (no single rows or personal data in a reply).
  Simple checks, enough to stop an LLM that writes `SELECT *` by accident.
- **Dropped: hardening against an attacker.** No rules written to stop a person who is
  trying to get round the checks. A limit that narrows what the bot can answer, without
  protecting one of the brakes above, is not added.

## User stories

### The bot can

- C1. As a PM, I ask how much revenue we made last month, our total revenue or how many
  users we have, and get a ✅ verified number.
- C2. As a marketer, I ask how many people signed up in a month, split by device or region,
  and get a small table.
- C3. As an analyst, I ask for revenue by payment method in a month, and get a small table.
- C4. As a PM, I ask how many subscriptions paid in a period.
- C5. As an analyst, I ask for revenue or signups per month over a year (up to 12 rows).
- C6. As an analyst, I ask for signups per day over a quarter (about 90 rows), and get the table.
- C7. As an analyst, I ask for each payment method's share of revenue.
- C8. As a PM, I ask about a period with no data (for example 2021; payments start in
  2022), and am told there is no data for it.
- C9. As a PM, I ask how many active users we had last month.
- C10. As a PM, I ask for our trial-to-paid conversion rate, counting only trials that have ended.
- C11. As an analyst, I ask about subscriptions, plans or churn (monthly churn from missed
  renewals isn't a measure in the table files).
- C12. As a marketer, I ask for revenue by region, which needs two tables (a join).
- C13. Every answer says which tables it used and what it assumed, is labelled ✅ or 🔍
  "check before sharing", and is followed by its query in the thread.
- C14. I see how the bot read my question ("I read this as: …"), so I can tell if it
  misunderstood me.

### The bot can't, and says so

- N1. Questions about data we don't have (marketing channel, the weather): "We don't have
  that data", with a short reason.
- N2. A list of single users or payments: no rows are posted (aggregates only).

### Out of v1 (not built, no special reply)

- Follow-up questions in a thread: each mention is read on its own, so "and in July?"
  doesn't use the earlier question.
- Verified metrics other than the three above. Asking back, or the user confirming the
  rewritten question before it runs.
- Charts. The first addition after v1: our own fixed code (no LLM) draws a simple chart
  from the result table, posted with the table.
- Changing any data.

## Stages

### Intake

- **In:** the bot answers mentions in the allowed channels only (`SLACK_ALLOWED_CHANNELS`)
  and stays silent elsewhere. It blocks empty questions and questions over 500 characters,
  each with a fixed reply. A question ID ties every log line of a question together.
  "Working on it…" is posted once a question gets through.
- **Out:** a per-user allowlist. Thread context and follow-ups.

### Triage

- **Matches the question to the v1 tables** from the table files, seeing each table's
  summary, measures, columns and joins, and says whether it asks for exactly one of the
  verified metrics (see Metrics). "Revenue last month" matches whether it is asked as "last
  month" or as "August 2026". A question with a split, another period or any other change
  goes to the exploratory lane, not the metric.
- **The LLM recommends, the code checks.** One LLM call returns the parts of the question
  no table holds (`missing`), the tables, the assumptions, the verified metric (if any), a
  recommended route and a short reason for a refusal. The code checks it against the
  brakes; where they disagree, the safer side wins:
  - a non-empty `missing` list is refused;
  - table names must be v1 tables, and an answer needs at least one;
  - "verified" holds only for a metric ID in the list, with exactly that metric's table;
    otherwise the question goes to the exploratory lane.
- **Triage rewrites the question:** the measure, the tables' terms and any split spelled
  out, and relative periods made fixed from the analysis date ("last month" becomes "August
  2026"). The Engine gets the rewrite; the reply shows it ("I read this as: …"). No confirm
  step in v1.
- **A refusal says why**, with the LLM's reason escaped for Slack; without a reason, the
  reply is a fixed "We don't have that data." No fixed suggestion follows it.
- **One handoff for every route.** Triage passes on the same fields whatever the route:

  | Field | Exploratory (🔍) | Verified (✅) | Refuse |
  |---|---|---|---|
  | `question_id` | ✓ | ✓ | ✓ |
  | `question`: the user's words, unchanged | ✓ | ✓ | ✓ |
  | `rewritten_question` | ✓, given to the Engine | the metric's fixed reading, shown only | empty |
  | `route`: `exploratory`, `verified` or `refuse` | ✓ | ✓ | ✓ |
  | `tables`: names of v1 tables, checked | one or more | the metric's table | empty |
  | `metric`: an ID from a fixed list in code | empty | for example `revenue_last_month` | empty |
  | `assumptions`: how unclear words were read | ✓, also given to the Engine | empty | empty |
  | `reason`: why it was refused | empty | empty | ✓ |

  Metrics reads only `metric`: no question text reaches its query.
- **The Engine gets the tables Triage named, plus the tables needed to join them.** The
  code adds them from the joins in the table files (payments and users get subscriptions).
  Any other missed table ends in "couldn't answer", which shows in testing, rather than a
  wrong table giving a wrong number.

### Engine

- **In:** PandasAI 3.0.0 with gpt-4.1-mini on the tables Triage named and those that connect
  them: one dataframe per table, joined only on the keys in the table files. A fresh agent per question. It gets the
  rewritten question, Triage's assumptions and the analysis date, and returns the lane
  result (🔍).
- **A table file for every v1 table**, shared with Triage: columns, ID and date columns,
  measures, the table's own rules and joins. The rules for every table are given once with
  the question and match the guardrail below. Notes for people aren't sent.
- **Brakes kept:**
  - The read-only database role.
  - No rows in the LLM prompt (PandasAI's sample of each table stays empty).
  - An answer only if at least one checked query ran.
- **The SQL guardrail, simple.** Every query PandasAI writes must be:
  - one SELECT, on the Engine's tables only, joined only on the keys in their table
    files;
  - aggregates only: every output column is an aggregate or a GROUP BY key, and `*` only
    in `COUNT(*)`;
  - IDs only counted in the output; in `JOIN … ON` and `WHERE` they may be used freely;
  - no GROUP BY on a raw timestamp (any truncation or a cast to date is fine, hours
    included);
  - no `CURRENT_DATE` or `NOW()`: the analysis date is given.

  Everything else is allowed: WITH, window functions, ROLLUP, any aggregate or function.
- **No code check and no sandbox.** Accepted risk: someone in the test channel who tries
  can steer the generated code into reading the bot's secrets. The Docker sandbox is the
  later fix.
- **No caps that refuse an answer.** PandasAI is told to answer as a number, text or table,
  never a chart. Output cuts long results (see Output).

### Metrics

- **In:** three stored metrics, each one fixed SQL query written by hand and checked
  against the database:

  | Metric ID | What it is | Table |
  |---|---|---|
  | `total_users` | All user accounts | `public.users` |
  | `total_revenue` | All revenue to the analysis date | `public.payments` |
  | `revenue_last_month` | Revenue in the last complete month (August 2026; $97,036, test question 1) | `public.payments` |

- **No LLM and no SQL guardrail.** They run on the read-only role through the Engine's
  connection, and return the lane result labelled ✅ with the stored query as `query`.
- **Out:** parameters (another month, a split), more metrics. A question that needs them goes
  to the exploratory lane.

### Output

- **One result shape for both lanes**, so Output has one answer template:

  | Field | Exploratory (🔍) | Verified (✅) |
  |---|---|---|
  | `ok`: False when the lane couldn't answer | ✓ | ✓ |
  | `label`: ✅ or 🔍, set by the lane | 🔍 | ✅ |
  | `result`: the answer | ✓ | ✓ |
  | `query`: the SQL that ran | as PandasAI wrote it | the stored query |
  | `tables`: the tables the query used | ✓ | the metric's table |
  | `assumptions`: the lane's own readings | ✓ | ✓ |

- **The answer, top to bottom:**
  1. The label: "✅ *Verified:* from a checked, stored query." or "🔍 *Check before
     sharing:* the AI wrote this query from your question."
  2. "I read this as: …" (the rewritten question).
  3. The result.
  4. "Based on:" the tables.
  5. The assumptions, if any.
  6. A short footer: "Data up to 2026-09-24 · Question ID: …".

  The query follows in the same thread as an SQL snippet. If the upload fails, it is a
  text message instead ("Query:" and the SQL in a code block).
- **Slack layout:** every reply replaces "Working on it…" when there is one (a new post if
  the edit fails) and goes out in Slack section blocks of at most 3,000 characters; a code
  block split across two is closed in each. Was the stretch goal (item 19), with a "Show
  query" button the user dropped for the snippet.
- **Numbers:** thousands separators everywhere, table cells included; a single number keeps
  its label from the query (`revenue_usd: 97,036`); a small number isn't rounded to 0.
  A rate is a percent: the Engine gives it ×100 in a column whose name ends in `_pct`, and
  Output adds `%` there only (`churn_rate_pct: 0.835%`).
- **Other replies:**
  - Refusal: "We don't have that data: {reason}", or without a reason "We don't have
    that data."
  - "No data for that period." for an empty result or a NaN, in the answer template.
  - A table longer than 100 rows is cut at 100 with "showing 100 of N rows".
  - Couldn't answer: "I couldn't answer this. Try rephrasing, or ask the analytics team."
- **Unchanged from the full design:** the blocked replies, "Working on it…", escaping text
  for Slack.
- **Out:** the runtime assumptions list (PROJECT_CONTEXT, Key inputs and outputs). The
  assumptions show in each reply; the eval traces after v1 track which keep coming back.
