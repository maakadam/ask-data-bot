# Build assumptions

One line each: assumptions not covered by the prompt or docs.

- SLACK_SIGNING_SECRET was added because the course asks for it. Socket Mode does not use it, but it is treated as a secret (checked by `scripts/check_credentials.py`) in case the bot moves to an HTTP endpoint.
- `#analytics` in the couldn't-answer reply is a placeholder from the earlier design notes; replace it with the real help channel.
- Questions over 500 characters are blocked. No limit was given; 500 fits any real question.
- The question ID is the first 12 hex characters of a UUID4: short enough to quote, unique enough for the log.
- The Engine returns its result as text (`EngineResult.result`); the real Engine PR decides how PandasAI's result becomes text.
- Triage refusals carry an optional `suggestion` (what to offer instead, as in Q5), added after the fixed refusal text.
- Log lines hold the step, decision and short fields only, not the question text or results; inputs and outputs are added with the real Triage and Engine.
- The thread to reply in is the message's `thread_ts`, or its `ts` if it starts a new thread.
- The allowed channels come from `SLACK_ALLOWED_CHANNELS`, as comma-separated Slack channel IDs.
- Until the real Triage and Engine are built, `main.py` uses placeholders: Triage always answers on `payments`, and the Engine returns a fixed text with no numbers, so no made-up figure reaches Slack.
- The bot is started with `poetry run python -m ask_data_bot.main` and only answers while that process runs.
- No check for a mention that Slack delivers twice (for example after a Socket Mode reconnect): it is rare, and the thread would only get a second answer. Revisit if it shows up in the log.
- `slack_sdk` is imported directly (for `SlackApiError`) without being listed in `pyproject.toml`: slack-bolt is built on it and always installs it.
