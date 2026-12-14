"""Entry point: ``poetry run python -m ask_data_bot.main`` starts the bot.

Secrets, the channel allowlist and the read-only database role come from env
vars (see .env.example).
"""

import logging
import os

from dotenv import load_dotenv
from langchain_openai import ChatOpenAI
from slack_bolt.adapter.socket_mode import SocketModeHandler

from ask_data_bot.engine.reasoner import make_engine, setup_pandasai
from ask_data_bot.engine.semantic_layer import load_datasets
from ask_data_bot.graph import make_graph
from ask_data_bot.slack_app import make_app, parse_allowlist
from ask_data_bot.triage.router import make_router
from ask_data_bot.verified.metrics import make_metrics

logger = logging.getLogger("ask_data_bot")

# The OpenAI model the Router uses. Temperature 0 keeps the routing repeatable.
TRIAGE_MODEL = "gpt-4.1-mini"

# The OpenAI model PandasAI uses to write the query, through LiteLLM.
ENGINE_MODEL = "gpt-4.1-mini"


def read_connection() -> dict:
    """Read the read-only database role from env vars, as PandasAI wants it."""
    return {
        "host": os.environ["DB_HOST"],
        "port": int(os.environ.get("DB_PORT", "5432")),
        "user": os.environ["DB_USER"],
        "password": os.environ["DB_PASS"],
        "database": os.environ["DB_NAME"],
    }


def build_graph(allowed_channels: set[str]):
    """Build the bot's graph with the real LLM, PandasAI and database, no Slack.

    Used by ``main()`` and by the eval (``eval/connect.py``). Reads the
    OpenAI key and the database role from env vars.
    """
    # ChatOpenAI reads OPENAI_API_KEY from the environment.
    llm = ChatOpenAI(model=TRIAGE_MODEL, temperature=0, timeout=30, max_retries=2)
    triage_fn = make_router(llm)

    setup_pandasai(ENGINE_MODEL)
    datasets = load_datasets(read_connection())
    engine_fn = make_engine(datasets)

    def run_query(table, sql):
        """Run a stored query on the read-only role, through the Engine's loader."""
        return datasets[table]["df"].execute_sql_query(sql)

    metrics_fn = make_metrics(run_query)

    return make_graph(triage_fn, engine_fn, metrics_fn, allowed_channels)


def main() -> None:
    """Read the settings from env vars, build the graph and start the bot."""
    load_dotenv()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    allowed_channels = parse_allowlist(os.environ.get("SLACK_ALLOWED_CHANNELS"))
    if not allowed_channels:
        logger.warning("SLACK_ALLOWED_CHANNELS is empty: the bot will post nowhere.")

    graph = build_graph(allowed_channels)
    app = make_app(graph, os.environ["SLACK_BOT_TOKEN"])
    SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start()


if __name__ == "__main__":
    main()
