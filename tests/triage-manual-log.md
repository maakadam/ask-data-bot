# Triage manual-test log

The routes the bot gave in the Slack test channel, one column per run. Questions 1 to 5
are from [test-questions.md](test-questions.md); 6 to 9 are extra checks. Routes only: no
answers, numbers or user data. A seed for a later eval dataset.

Routes: **answer**, **not yet** ("not in the bot yet"), **no data** ("we don't have that
data"), **error** (the couldn't-answer reply), **-** (not asked in that run). Since item 10,
"not yet" reads "We don't have that data: the bot can't answer questions on this data yet."
(the temporary rule).

| # | Question | Expected | PR #8, round 2 | PR #9, round 1 | PR #9, round 2 | PR #9, round 3 | Item 11 | Item 20 |
|---|---|---|---|---|---|---|---|---|
| 1 | How much revenue did we make last month? | answer (`public.payments`) | answer | answer | answer | answer | - | answer |
| 2 | How many people signed up in August 2026, split by device? | answer (`public.users`) | answer | answer | answer | answer | - | answer |
| 3 | How many active users did we have last month? | not yet | error ✗ | not yet | not yet | not yet | not yet | not yet |
| 4 | What's our trial-to-paid conversion rate? | not yet | not yet | not yet | not yet | not yet | not yet | not yet |
| 5 | Which marketing channel brings in the most signups? | no data | not yet ✗ | answer ✗ | answer ✗ | answer ✗ | answer ✗ | no data |
| 6 | What's our monthly churn rate? | not yet | not yet | not yet | not yet | not yet | - | not yet |
| 7 | What was revenue by country last month? | not yet | not yet | not yet | not yet | not yet | - | not yet |
| 8 | What was revenue by payment method in August 2026? | answer (`public.payments`) | answer | answer | answer | answer | - | answer |
| 9 | What was the weather in Stockholm last month? | no data | no data | no data (poor suggestion) | no data | no data | - | no data |

Notes:

- PR #8, round 2, question 3: before the `view` fix it was answered on `public.users` as
  "users with an account" (a wrong answer); after the fix it got the couldn't-answer reply.
- PR #9, round 1, question 5: answered on `public.users`, reading "marketing channel" as
  "signup source or signup device" (a near match through an assumption).
- PR #9, round 1, question 9: the suggestion was an unrelated question ("What was the total
  revenue last month?") instead of saying what the bot can answer.
- Between PR #9 rounds 1 and 2: a prompt rule against stretching a word to fit a table, and
  suggestions in plain words (`V1_TOPICS`) with no table names.
- PR #9, round 2, question 5: still answered on `public.users` (same near match). Left
  failing on purpose: the table descriptions have no columns, so the matcher can't see
  that no table has a marketing-channel split, and a topic-specific note would be a
  semi hard-coded fix. Question 9's suggestion now says what the bot can answer.
- Between PR #9 rounds 2 and 3 (review fixes): the LLM no longer writes the suggestion;
  every refusal ends with one fixed sentence on what the bot can answer, and the prompt
  no longer says what v1 answers. Also a rule against returning a view named inside a
  description, and a new no-data example unrelated to marketing.
- PR #9, round 3, question 5: still answered on `public.users`, now reading "marketing
  channel" as "signup device or region as no explicit marketing channel table exists". Left
  failing, as decided in round 2.
- Item 11 (PR #16), question 5: still answered on `public.users`, with the assumption
  "marketing channel means signup device or country as proxy", although the prompt now lists
  each loaded table's columns.
- Item 20, after one refusal example on another topic (revenue by customer age group):
  question 5 still answered, with the assumption "marketing channel means signup device".
- Item 20, after the `missing` field and its code check: question 5 refused, "we don't have
  data on marketing channels; we have signup data by region and device type." Questions 1
  and 2 still answered.
- Item 20, after the review fixes (missing named first, a reason whenever it isn't empty):
  all nine as expected. Question 9 now has a reason too: "we don't have weather data or data
  by city; we only have region-level user data."
- Questions 6 to 9 are written as asked in PR #8; small wording changes in Slack are fine.
