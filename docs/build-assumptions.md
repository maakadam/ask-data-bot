# Build assumptions

One line each: assumptions not covered by the prompt or docs.

- SLACK_SIGNING_SECRET was added because the course asks for it. Socket Mode does not use it, but it is treated as a secret (checked by `scripts/check_credentials.py`) in case the bot moves to an HTTP endpoint.
- `#analytics` in the couldn't-answer reply is a placeholder from the earlier design notes; replace it with the real help channel.
- Questions over 500 characters are blocked. No limit was given; 500 fits any real question.
- The question ID is the first 12 hex characters of a UUID4: short enough to quote, unique enough for the log.
- The Engine returns its result as text (`EngineResult.result`); the real Engine PR decides how PandasAI's result becomes text.
- Triage refusals carry an optional `suggestion` (what to offer instead, as in Q5), added after the fixed refusal text.
- Log lines hold the step, decision and short fields only, not the question text or results; inputs and outputs are still deferred: the real Triage logs only its route and view, and a rejected LLM reply only its error type.
- The thread to reply in is the message's `thread_ts`, or its `ts` if it starts a new thread.
- The allowed channels come from `SLACK_ALLOWED_CHANNELS`, as comma-separated Slack channel IDs.
- Until the real Engine is built, `main.py` uses a placeholder Engine that returns a fixed text with no numbers, so no made-up figure reaches Slack. (Triage was a placeholder too until item 3.)
- The bot is started with `poetry run python -m ask_data_bot.main` and only answers while that process runs.
- No check for a mention that Slack delivers twice (for example after a Socket Mode reconnect): it is rare, and the thread would only get a second answer. Revisit if it shows up in the log.
- `slack_sdk` is imported directly (for `SlackApiError`) without being listed in `pyproject.toml`: slack-bolt is built on it and always installs it.
- Triage uses `gpt-4.1-mini` (the user's choice), set as `TRIAGE_MODEL` in `main.py` rather than an env var, with a 30-second timeout and 2 retries.
- View names are the full table names from the knowledge index (`public.payments`, `public.users`), so the reply says "Based on the `public.payments` view".
- The excluded table in `index.yaml` (`marts.user_revenue_summary`) is left out of the Router prompt: revenue questions go to `public.payments` anyway.
- Triage assumptions are only how the LLM read an unclear word; dates and periods ("last month") are for the Engine to settle.
- The excluded table in `index.yaml` counts as an unknown name if the LLM returns it, so it ends in the couldn't-answer reply, not "not in the bot yet".
- A table the LLM names twice counts once (`public.payments` twice is an answer on `public.payments`).
- Table names from the LLM must match the index exactly; no trimming or case fixes. A near miss ends in the couldn't-answer reply.
- `V1_SUGGESTION` (the sentence after every refusal) is written by hand from the two v1 table descriptions; update it when `V1_VIEWS` changes. It lives in `triage/index.py`, not in `output/formatter.py`, because item 5 doesn't touch the output; the formatter adds it after the refusal text as before.
- The prompt examples are made up, and none is one of the manual-test questions or close to one, so the manual check tests matching, not memory.
- The prompt files are read once when the Router is built, so a missing file stops the bot at startup, not on the first question.
- `V1_NOTES` starts with one note (churn, renewals and plans need `public.subscriptions`), from the first manual test; more are added only when a test question shows a trap.
