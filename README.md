# Ask data bot

A Slackbot that answers questions about company data in plain English. Mention it in the test
channel with a question; it reads the question, writes and checks a SQL query, and replies in
the thread with the number or table, how it read the question, and the query it ran.

It answers from five tables of a subscription business: payments, users, sessions,
subscriptions and trials (the `public` schema). The data is a fixed snapshot: "last month"
means August 2026, and every reply says "Data up to 2026-09-24".

## For graders: asking a question

The bot runs on its owner's machine (Slack Socket Mode, no public URL), so **it only answers
while it is running**. Test in the time agreed with the owner.

1. Go to the test channel. The bot posts nothing in any other channel.
2. Mention the bot with your question, for example
   `@ask-data-bot How much revenue did we make last month?`
   (use the bot's name as it shows in the channel).
3. The bot replies in the thread: "Working on it…", which turns into the answer, then the SQL
   query it ran, as a snippet you can open.

What a reply can look like:

- **✅ Verified:** one of three stored, checked metrics (total users, total revenue, revenue
  last month).
- **🔍 Check before sharing:** the AI wrote the query from your question. The reply shows how
  it read the question ("I read this as: …") and any assumptions it made.
- **We don't have that data: …** the question needs data none of the tables holds; the reason
  may say what we have instead.
- **I couldn't answer this.** Something went wrong; try rephrasing.

Each mention is a new question: the bot doesn't remember earlier questions, so a follow-up has
to say everything again. Keep a question to at most 500 characters. The five test questions and
their expected answers are in [tests/test-questions.md](tests/test-questions.md).

## Running the bot

You need Python 3.11, [Poetry](https://python-poetry.org/), a read-only login to the Postgres
database, an OpenAI API key and a Slack app.

1. Install: `poetry install`
2. Slack app: turn on Socket Mode and create an app-level token with `connections:write`.
   Give the bot the scopes `app_mentions:read`, `chat:write` and `files:write` (for the
   query snippet), subscribe to the `app_mention` bot event, install the app to the
   workspace, and invite it to the test
   channel.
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
