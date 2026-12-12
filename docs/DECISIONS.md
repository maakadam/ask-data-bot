# Decisions

Build choices with their reasons, grouped by component. Updated in the same PR as the change.
This file and PROJECT_CONTEXT.md are the only sources for the design.

## Orchestration
- **LangGraph as a plain graph: one state, a node per subsystem, conditional edges to END for early replies.** The code has the same shape as the design diagram and follows the pattern from data-analyst-agent. The Metrics lane, the retry and the clarify/confirm exits later become new nodes, not a rewrite.
  Considered and dropped: plain Python functions (simpler now, a rewrite when the full design lands).
- **No checkpointer and no `interrupt`.** Memory is the Slack thread (design decision): each mention is a new run, and a reply in the thread is a new run too.
- **The graph takes its LLM and PandasAI calls as functions (`triage_fn`, `engine_fn`).** The smoke test runs the whole flow offline with fakes.
- **LangSmith off for now.** It would send questions and Slack user IDs to an outside service. Revisit for evals after v1: the test questions are made up and the results are aggregates.

## Docs
- **The design lives in this repo only: PROJECT_CONTEXT.md and this file.** The earlier design notes outside the repo have drifted from the build (for example "answer ID"), so they are no longer referenced.
- **The build order lives in docs/BACKLOG.md: one item per PR, each with its goal, what it may touch, what's out of scope and when it's done.** A review of the diff alone can't tell whether a PR did what was planned. With the item, the reviewer checks the changed files against the intent, and scope creep shows up as a change outside "may touch".
  Considered and dropped: GitHub issues (outside the repo, so a review of the local branch can't see them) and the local handover (not committed).
- **The v2 diagram is a snapshot in `docs/`, as a PNG only.** It shows the full design; PROJECT_CONTEXT.md says what v1 builds. If the design changes, redraw it and replace the PNG.

## Review
- **An independent review runs before the push, on PRs that change `ask_data_bot/`, `tests/` or `scripts/`.** Confirmed findings are fixed before the human review; the rest are listed with the reason in the PR. The reviewer gets the backlog item and PROJECT_CONTEXT.md, so it checks intent and scope, not just the diff.
- **The review skips `poetry.lock` (`-diff` in `.gitattributes`); `poetry check --lock` runs before every push instead.** The PR #4 review spent 68% of its 2,460 diff lines on the lock file, which is generated and can't be checked by reading. `poetry check --lock` confirms it matches `pyproject.toml`.
- **Docs-only PRs skip the review.** No code runs from them; the human review covers the wording.

## Python
- **Python 3.11 only.** LangGraph 1.x and langchain-openai 1.x need 3.11 or newer, and PandasAI v3 stops at 3.11.
  Considered and dropped: keeping 3.10 with LangGraph 0.6 (two major versions behind, and it resolved to a langchain-core dev pre-release).

## Intake
- **Outside the allowed channels the bot posts nothing.** Development stays in the test channel, and a reply elsewhere would already be a post outside it.
- **No per-user allowlist in v1: the channel allowlist is the only gate.** Anyone in the test channel can ask, graders included, and keeping a list of people up to date would only get in the way. The user check stays in Intake, unused (`main.py` passes an empty set, which lets everyone ask), so it can be switched on later without a rewrite.

## Logging
- **Question ID, not answer ID.** It is created in Intake when the question arrives, so it tracks the whole flow, blocked and refused questions included.

## Slack
- **Socket Mode only, with Bolt.** No public URL is needed, so the bot runs from any machine. HTTP mode is out of scope for v1.
- **"Working on it…" is posted by streaming the graph (`stream_mode="updates"`), after the Intake step lets the question through.** The graph stays free of Slack calls and the tests run it the same way. Blocked questions get only their blocked reply, and outside the allowed channels nothing is posted.
  Considered and dropped: a callback passed into `make_graph` (Slack logic inside the graph).
- **Bolt acks the mention before the handler runs.** A slow answer never makes Slack resend the event.
- **A failed Slack post is logged under the question ID, not raised; an unexpected graph error after "working on it…" still posts the couldn't-answer reply.** The thread never stops at "working on it…" without a reply.

## Triage
- **A failed Triage call, an unknown route or an answer without a view ends the run with the couldn't-answer reply.** Every question gets a reply and a logged outcome, and routes from the full design (clarify, confirm) can't crash v1.
- **The knowledge index is `index.yaml` from ai-analyst-start, copied as-is into `ask_data_bot/knowledge/beam/`; which tables v1 answers from is set in code (`V1_VIEWS`).** One source of truth with the analyst project, where the file is generated and its descriptions were checked against the data. It is re-copied, never edited here. The per-table files (`payments.yaml`, `users.yaml`) can join it for the Engine.
  Considered and dropped: a smaller v1 index written by hand (a second copy that would drift).
- **"Not in the bot yet" versus "we don't have that data" follows the index:** a table in the index but outside v1 is "not yet", no matching table is "no data". The split comes from the data we have, not from a hand-written list of topics. Questions that need two tables are "not yet" too, since v1 has no joins.
- **The Router sees only each table's name and description, not the measures, joins, golden queries or SQL conventions.** Those are for writing queries (the Engine); in a routing prompt they are noise, and the joins would suggest v1 can combine tables.
- **The Router uses OpenAI structured output (`with_structured_output` with a Pydantic model), `gpt-4.1-mini` at temperature 0.** The reply always has the right shape and the routes are a fixed list; temperature 0 keeps the routing repeatable; the mini model is fast and cheap for a short classification.
- **After the LLM, plain code checks that an answer's view is a v1 view.** Structured output fixes the shape, not the content: an answer on `public.sessions` or a made-up view raises, and the existing safety net posts the couldn't-answer reply.
- **`view` is a plain string in the structured output, not a list of the v1 views.** With the list, strict structured output let the model name only `public.payments` or `public.users`, so a question it matched to `public.sessions` became an answer on `public.users` (manual test, question 3): a wrong answer instead of the couldn't-answer reply. A misspelt view now costs a couldn't-answer reply, which is the safer failure.
- **Corrections the copied index can't carry are hand-written v1 notes in code (`V1_NOTES`), added to the Router prompt.** The first manual test routed "monthly churn rate" to `public.payments`, because the index's descriptions point churn there, but churn needs the plan from `public.subscriptions` (a join). One line per known trap keeps the index untouched and the fix easy to read.
- **The prompt makes "not yet" name a table, keeps suggestions to questions the bot can answer, and keeps dates out of Triage.** The first manual test refused the marketing-channel question as "not yet" (a catch-all), suggested questions the bot would then refuse (DAU, trials started), and read "last month" as before today's date, which is wrong for data that ends in September 2026.
- **The question goes in the user message, never in the system prompt.** The rules stay apart from what the user typed.
- **The Router's free text (suggestion, assumptions) reaches Slack, escaped and under the 🔍 label, with no other check.** It comes from the asker's own question in their own thread, and every v1 answer already says "check before sharing". Revisit if replies in the test channel show numbers or off-topic text in it (the log doesn't hold this text).
  Considered and dropped: dropping text with digits (would also drop good suggestions such as "signups in August 2026").

## Output
- **Text that doesn't come from a template is escaped for Slack (`&`, `<`, `>`).** Slack reads `<...>` as a link or mention even in code blocks: SQL with `<` would show garbled, and data could ping a channel.
- **Every reply text, early replies included, comes from templates in `output/formatter.py`.** One place for the wording, and no LLM writes any of it.
