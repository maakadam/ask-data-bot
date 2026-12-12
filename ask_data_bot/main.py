"""Entry point: starts the Slackbot in Socket Mode.

Run with ``poetry run python -m ask_data_bot.main``. Tokens, the channel
allowlist and the OpenAI key come from env vars (see .env.example).
"""

import logging
import os

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from slack_bolt.adapter.socket_mode import SocketModeHandler

from ask_data_bot.graph import EngineResult, make_graph
from ask_data_bot.slack_app import make_app, parse_allowlist
from ask_data_bot.triage.router import make_router

logger = logging.getLogger("ask_data_bot")

# The OpenAI model the Router uses. Temperature 0 keeps the routing repeatable.
TRIAGE_MODEL = "gpt-4.1-mini"


def placeholder_engine(question: str, view: str) -> EngineResult:
    """Stand in for the real Engine until it is built: no data, no numbers."""
    return {
        "ok": True,
        "result": "Placeholder answer: the real Engine isn't built yet.",
        "query": "",
        "assumptions": [],
    }


def main() -> None:
    """Read the settings from env vars, build the graph and start the bot."""
    load_dotenv()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    allowed_channels = parse_allowlist(os.environ.get("SLACK_ALLOWED_CHANNELS"))
    if not allowed_channels:
        logger.warning("SLACK_ALLOWED_CHANNELS is empty: the bot will post nowhere.")

    # ChatOpenAI reads OPENAI_API_KEY from the environment.
    llm = ChatOpenAI(model=TRIAGE_MODEL, temperature=0, timeout=30, max_retries=2)
    triage_fn = make_router(llm)

    # No per-user allowlist in v1: everyone in an allowed channel may ask.
    graph = make_graph(triage_fn, placeholder_engine, allowed_channels, set())
    app = make_app(graph, os.environ["SLACK_BOT_TOKEN"])
    SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start()


if __name__ == "__main__":
    main()
