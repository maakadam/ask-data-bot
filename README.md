# Ask data bot

Ask a question about the company's data in plain English, right in Slack, and get the number
back, with how the bot read the question and the SQL it ran.

It knows five tables of a subscription business: payments, users, sessions, subscriptions and
trials. The data is a fixed snapshot, so "last month" means August 2026, and every reply says
"Data up to 2026-09-24".

## Try it

Mention the bot in the test channel:

```
@Analyst Agent by Viktor Stenstrom How much revenue did we make last month?
```

A few things to know:

- It runs on its owner's machine, so **it only answers while it's running**.
- It only replies in the test channel.
- Each mention is a fresh question. It doesn't remember the last one, so say everything again.
- Keep a question under 500 characters.

Need ideas? The five test questions and their expected answers are in
[tests/test-questions.md](tests/test-questions.md).

## What a reply looks like

The bot answers in the thread. First you see "Working on it…", and a few seconds later that
same message turns into the answer:

```
✅ Verified: from a checked, stored query.
I read this as: Total revenue in August 2026.

revenue_usd: 97,036

Based on: public.payments
Data up to 2026-09-24 · Question ID: 3f9c2a7b81d4
```

Right below it comes the query it ran, as a folded SQL snippet. Click it to open:

```sql
SELECT SUM(amount_usd) AS revenue_usd
FROM public.payments
WHERE payment_date >= DATE '2026-08-01'
  AND payment_date < DATE '2026-09-01'
```

The first line tells you how much to trust the answer:

- **✅ Verified:** one of three stored, checked metrics (total users, total revenue, revenue
  last month).
- **🔍 Check before sharing:** the AI wrote the query from your question. The reply also lists
  any assumptions it made.
- **We don't have that data: …** no table holds what the question needs. The reason may say
  what we do have.
- **I couldn't answer this.** Something went wrong. Try rephrasing.

## How it works

```mermaid
flowchart LR
    S(["Slack mention"]) --> I["Intake"]
    I --> T["Triage"]
    T -- "AI writes the query" --> E["Engine 🔍"]
    T -- "stored metric" --> M["Metrics ✅"]
    E --> O["Output"]
    M --> O
    O --> R(["Reply in the thread"])
    I -. "other channel" .-> X(["no reply"])
    I -. "empty or too long" .-> R
    T -. "we don't have that data" .-> R
```

Each step is one node in a [LangGraph](https://langchain-ai.github.io/langgraph/) graph.
Below, each step is followed by the key design choices it makes. The reasons behind each one
are in [docs/DECISIONS.md](docs/DECISIONS.md).

### Slack mention

The bot listens for mentions over Socket Mode, posts "Working on it…", and runs the graph.

- **Socket Mode, no public URL.** The bot runs from any laptop, with no server to host.
- **One message per question.** "Working on it…" is edited into the answer, so the thread
  holds just the answer and its query.
- **The query is a snippet, not a button.** It needs no extra Slack setup and no store of
  past queries.

More: [DECISIONS, Slack](docs/DECISIONS.md#slack).

### Intake

Intake checks the message before any AI sees it.

- **The test channel is the only gate.** Anyone invited there can ask. Anywhere else, the bot
  stays silent.
- **Cheap checks first.** An empty or over-long question gets a short reply with no LLM call.
- **Every question gets an ID** at the start, so one log line per step tracks it from
  mention to reply.

More: [DECISIONS, Intake](docs/DECISIONS.md#intake) and [Logging](docs/DECISIONS.md#logging).

### Triage

Triage makes one LLM call that reads the question against the table descriptions. It picks
the tables, rewrites the question in fixed terms ("last month" → "August 2026") and suggests a
route.

- **The LLM recommends, code decides.** Code checks the route, and where the two disagree, the
  safer side wins.
- **It first lists what no table holds.** If anything is missing, the bot refuses rather than
  pass off a near match as the answer (for example, signup device read as marketing channel).
- **A stored metric needs an exact match.** If there's any doubt, the question goes to the 🔍
  lane.

More: [DECISIONS, Triage](docs/DECISIONS.md#triage).

### Engine 🔍

The Engine has [PandasAI](https://docs.pandas-ai.com/) write and run SQL on the tables Triage
picked, through a read-only database login.

- **Every query is checked before it runs:** one SELECT, only those tables, joins only on
  known keys, aggregates only (no single rows about people).
- **No data in the prompt.** The LLM sees the table descriptions, never a sample of rows.
- **One fixed analysis date (2026-09-24)**, so "last month" always means the same thing.

More: [DECISIONS, Engine](docs/DECISIONS.md#engine).

### Metrics ✅

Three questions people ask all the time have a stored SQL query, checked by hand.

- **No LLM and no generated SQL.** The stored query runs as written, and the reply shows that
  metric's fixed reading, so the ✅ never sits on a number from a different query.

More: [DECISIONS, Verified lane](docs/DECISIONS.md#verified-lane-metrics).

### Output

Output turns the result into the reply.

- **Every word comes from a template, never from the LLM.** Text from outside the bot is
  escaped for Slack.
- **Numbers are made readable:** thousands separators, a small number never shows as 0, and
  a rate shows as a percent.
- **Long tables are cut, not refused**, with a note saying how many rows there were.

More: [DECISIONS, Output](docs/DECISIONS.md#output).

## Running the bot

You need Python 3.11, [Poetry](https://python-poetry.org/), a read-only login to the Postgres
database, an OpenAI API key and a Slack app.

1. Install: `poetry install`
2. Slack app: turn on Socket Mode and create an app-level token with `connections:write`.
   Give the bot the scopes `app_mentions:read`, `chat:write` and `files:write` (for the
   query snippet), subscribe to the `app_mention` bot event, install the app to the
   workspace, and invite it to the test channel.
3. Copy `.env.example` to `.env` and fill it in: the read-only database login, the OpenAI key,
   the Slack tokens and the test channel's ID (`SLACK_ALLOWED_CHANNELS`). Secrets stay in
   `.env`, which is never committed.
4. Run: `poetry run python -m ask_data_bot.main`

The bot answers as long as this process runs; stop it with Ctrl+C.

## Tests

```
poetry run pytest -q
poetry run ruff check .
```

The tests run offline, with fakes for Slack, the LLM and the database.

The eval (live: it asks the LLM and the database) scores the bot on labelled questions;
see [eval/README.md](eval/README.md).

## Docs

- [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md): the full design and architecture.
- [docs/MVP.md](docs/MVP.md): what v1 does and doesn't do.
- [docs/DECISIONS.md](docs/DECISIONS.md): the build choices and why.
- [docs/BACKLOG.md](docs/BACKLOG.md): the build order, one item per PR.
