# MVP spec

What v1 (the MVP) does and doesn't do. This file sets the v1 scope; PROJECT_CONTEXT.md
gives the full design and the reasons behind it, and docs/DECISIONS.md the build choices.
Where they disagree about v1, this file wins.

**Change rule:** the v1 scope changes only by editing this file, with the user's OK, in a PR
of its own or in the PR that needs the change. Anything not listed under "In" is out.

**Status:** Goal, threat model, scope and Intake are settled. User stories are a draft.
How Triage, the Engine, Metrics and Output do their work is still to be reviewed.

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
| Verified lane (Metrics) | One stored metric: revenue in the last complete month, no parameters, no LLM. Labelled ✅ |
| Data | Every table in the knowledge index (`index.yaml`), except the one it marks excluded |
| Thread context | Not used |

**Analysis date:** one date for the whole bot, hard-coded as 2026-09-24, the last day of
the data snapshot. "Today", "this month" and "last month" are read from it, never from the
real date; the last complete month is August 2026. Triage, the Engine and Metrics all use
it, and every answer states it as an assumption. The data is a fixed snapshot, so the date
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

This replaces "When v1 is done" in PROJECT_CONTEXT.md.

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

Draft: confirm or change each line. "Today" is what the bot did in the manual Slack tests,
or what the code does where it wasn't tested.

### The bot can

| # | Story | Today |
|---|---|---|
| C1 | As a PM, I ask how much revenue we made last month, and get a ✅ verified total. | Works, but as 🔍 (Q1) |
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
| C13 | Every answer says which tables it used, what it assumed and the query, and is labelled ✅ (verified lane) or 🔍 "check before sharing" (exploratory lane). | Works for 🔍 |
| C14 | As a PM, I see how the bot read my question ("I read this as: …"), so I can tell if it misunderstood me. | Not built |

### The bot can't, and says so

| # | Story | Reply | Today |
|---|---|---|---|
| N1 | Questions about data we don't have (marketing channel, the weather). | "We don't have that data", with a short reason | Weather works, without a reason; marketing channel is answered on `public.users` (Q5, issue #10) |
| N2 | A list of single users or payments. | No rows are posted | Works (aggregates only) |

### Out of v1 (not built, no special reply)

- Follow-up questions in a thread: each mention is read on its own, so "and in July?"
  doesn't use the earlier question.
- Verified metrics other than the one above. Asking back, or the user confirming the
  rewritten question before it runs.
- Charts.
- Changing any data.

## Stages

### Intake (settled)

- **In:** the bot answers mentions in the allowed channels only (`SLACK_ALLOWED_CHANNELS`)
  and stays silent elsewhere. It blocks empty questions and questions over 500 characters,
  each with a fixed reply. A question ID ties every log line of a question together.
  "Working on it…" is posted once a question gets through.
- **Out:** a per-user allowlist (to be removed from the code: it is switched off and
  protects nothing). Thread context and follow-ups.

### Triage (to be reviewed)

- **In (from Scope):** matches the question to the tables in the index, and says whether it
  asks for exactly the one verified metric: total revenue in the last complete month
  (August 2026), asked as "last month" or by its name. A question with a split, another
  period or any other change goes to the exploratory lane, not the metric.
- **The LLM recommends, the code checks.** One LLM call returns the tables, the
  assumptions, whether the question is the verified metric, and a recommended route
  (answer or refuse, with a short reason for a refusal). The code doesn't decide the route;
  it checks the recommendation against the brakes: table names must be in the index, an
  answer needs at least one table, and "verified" holds only for the one metric on
  `public.payments`. When they disagree, the safer side wins: an answer without tables is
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
  | `tables`: names from the index, checked | one or more | `public.payments` | empty |
  | `metric`: an ID from a fixed list in code | empty | `revenue_last_month` | empty |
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
  questions in the tables' own terms.
- **No hand-written matching notes to start with.** The churn note is dropped: it
  contradicted the index, and was only there while subscriptions was outside v1. The empty
  notes list stays for traps found in testing.
- **No fixed suggestion after a refusal.** The refusal reason may say what we have
  instead, as test question 5 expects ("signups by region or signup device").
- **The `_latest` views count as their tables.** A table name from the LLM may also be
  the `_latest` view the index tells it to read (`ml.churn_snapshot_latest`,
  `ml.trial_snapshot_latest`), so a question we can answer isn't lost to a name check.

### Engine (to be reviewed)

- **In (from Scope):** PandasAI on every table Triage named, joins included.

### Metrics (to be reviewed)

- **In (from Scope):** runs the stored query for revenue in the last complete month.

### Output (to be reviewed)

- **One result shape for both lanes.** The Engine and Metrics return the same fields, so
  Output has one answer template and doesn't need to know which lane ran:

  | Field | Exploratory (🔍) | Verified (✅) |
  |---|---|---|
  | `ok`: False when the lane couldn't answer | ✓ | ✓ |
  | `label`: ✅ or 🔍, set by the lane | 🔍 | ✅ |
  | `result`: the answer | ✓ | ✓ |
  | `query`: the SQL that ran | as PandasAI wrote it | the stored query |
  | `tables`: the tables the query used | ✓ | `public.payments` |
  | `assumptions`: the lane's own, such as the analysis date | ✓ | ✓ |

  Output fills the template from the Triage handoff (question ID, rewritten question,
  Triage's assumptions) and this result. Which failures get their own reply (for example
  "no data for that period") is settled in the Engine review.

## Gaps between this spec and the build

- The per-user allowlist is still in the code (Intake).
- Only payments and users are in the bot, one table per question, with no joins.
- No Metrics lane and no ✅ label.
- Triage's code decides the route, there is no rewritten question or refusal reason, and
  the Engine gets only the question and one view. Output assumes every answer is 🔍.
- C6 and C8 fail today; C7 may. To be settled in the Engine review.
- Q5 is answered instead of refused (issue #10). The fix in this spec: Triage sees each
  table's columns.
- docs/DECISIONS.md still describes the v1 build as it is (`V1_VIEWS`, two tables are "not
  in the bot yet", no joins). Each entry is updated in the PR that changes that code.
- The analysis date is looked up per view at startup, not hard-coded, and Triage doesn't
  get it.
