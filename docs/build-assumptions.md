# Build assumptions

One line each: assumptions not covered by the prompt or docs.

- SLACK_SIGNING_SECRET was added because the course asks for it. Socket Mode does not use it, but it is treated as a secret (checked by `scripts/check_credentials.py`) in case the bot moves to an HTTP endpoint.
