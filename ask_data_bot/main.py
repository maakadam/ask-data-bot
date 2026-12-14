"""Entry point: starts the Slackbot in Socket Mode.

Run with ``poetry run python -m ask_data_bot.main``. Tokens, the channel
allowlist, the OpenAI key and the read-only database role come from env vars
(see .env.example).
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

# The schemas of the index tables, for the bare table names in the schema files.
SEARCH_PATH = "public,marts,ml"


def read_connection() -> dict:
    """Read the read-only database role from env vars.

    Returns
    -------
    dict
        Host, port, user, password and database, as PandasAI wants them.
    """
    return {
        "host": os.environ["DB_HOST"],
        "port": int(os.environ.get("DB_PORT", "5432")),
        "user": os.environ["DB_USER"],
        "password": os.environ["DB_PASS"],
        "database": os.environ["DB_NAME"],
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

    setup_pandasai(ENGINE_MODEL)
    # PandasAI 3.0.0 quotes a schema-qualified name as one identifier, so the
    # schema files use bare names. The role's search_path finds only public;
    # libpq reads this for every connection, so marts and ml are found too.
    os.environ["PGOPTIONS"] = f"-c search_path={SEARCH_PATH}"
    datasets = load_datasets(read_connection())
    engine_fn = make_engine(datasets)

    def run_query(table, sql):
        """Run a stored query on the read-only role, through the Engine's loader."""
        return datasets[table]["df"].execute_sql_query(sql)

    metrics_fn = make_metrics(run_query)

    graph = make_graph(triage_fn, engine_fn, metrics_fn, allowed_channels)
    app = make_app(graph, os.environ["SLACK_BOT_TOKEN"])
    SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start()


if __name__ == "__main__":
    main()
