# AGENTS.md

Read PROJECT_CONTEXT.md first, then docs/MVP.md. PROJECT_CONTEXT.md covers the full design and architecture; docs/MVP.md sets what v1 does and doesn't do.
PROJECT_CONTEXT.md, docs/MVP.md and docs/DECISIONS.md are the only sources for the design. Don't read design notes outside this repo: they are older and have drifted.

## Working rules
- Propose a plan in numbered steps, with the why for each. Wait for my OK before editing code.
- Keep changes minimal and the code basic: nothing clever that I couldn't explain.
- If a task falls outside the v1 scope in docs/MVP.md, ask first.
- Log every assumption not covered by the prompt or docs in docs/build-assumptions.md, one line each.

## Code
- Python 3.11, PEP 8, Ruff, NumPy-style docstrings.
- Manage dependencies with Poetry. Confirm before adding one.
- PandasAI is v3. Check the v3 docs: most examples online are v2, with a different API.

## Data and safety
- Don't break the guardrails or design rules in PROJECT_CONTEXT.md. If a task needs to, ask first.
- Connect to the database only with the read-only role. Never write code that changes data.
- No personal data in test fixtures, logs or commits. Use aggregates or made-up data.
- Never commit datasets, query results or large data files. Delete temporary files.
  Exception: eval runs in `eval/runs/` (aggregate answers), after a check for personal data.
- Keep secrets and tokens in env vars only (see .env.example). Never read or print .env.
- Slack: use only the test channel.

## Tests
- After changes, run `poetry run pytest -q` and `poetry run ruff check .` and share the results.
- Keep the tests offline: no Slack, LLM or database calls.
- Keep a smoke test of the whole flow with a fake Slack event and no LLM.
- Don't run the live acceptance test. I ask the five questions in tests/test-questions.md in the Slack test channel and paste the replies.

## Git
- Commit, push and open PRs only when asked.
- One branch and one PR per piece of work, with a prefix: repo/, feature/, fix/, docs/ or refactor/.
- Never push to main. Never force-push.
- Before every push: rebase onto origin/main, run the tests, run `poetry check --lock`, run `poetry run python scripts/check_credentials.py` and check the diff for personal data.
- Before pushing a PR that changes `ask_data_bot/`, `tests/` or `scripts/`: run an independent review of the branch (a fresh reviewer, given the PR's item in docs/BACKLOG.md, PROJECT_CONTEXT.md and docs/MVP.md). Check each finding against the current files, fix the confirmed ones, and list the rest with the reason in the PR description.
- Never merge a PR: I review and merge it, with a merge commit (not squash). After the merge, delete the branch locally and on origin.
- Before deleting a branch, check that its PR shows as merged and its commits are on origin/main.
- In PowerShell, pass commit messages and PR bodies through a file (`git commit -F`, `gh pr create --body-file`).
- Record design decisions in docs/DECISIONS.md, in the same PR as the change.
