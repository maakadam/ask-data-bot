"""The Reasoner: PandasAI v3 answers the question on the view Triage picked.

Every query PandasAI writes goes through the Engine guardrails before it runs,
and runs read-only. The analysis date is looked up in code at startup, not by
the LLM, so "last month" means the last complete month in the data.
"""

import datetime
import logging
import math
from numbers import Integral

import pandas as pd
import pandasai as pai
from pandasai import Agent
from pandasai.core.response import (
    DataFrameResponse,
    NumberResponse,
    StringResponse,
)
from pandasai_litellm.litellm import LiteLLM

from ask_data_bot.engine.code_check import check_code, contains_secret
from ask_data_bot.engine.guardrails import check_sql
from ask_data_bot.engine.semantic_layer import EngineDataset
from ask_data_bot.graph import EngineResult

# A result with more rows (or text lines) than this is a list, not an aggregate.
MAX_RESULT_ROWS = 50

# A text or table answer longer than this is not a short answer.
MAX_TEXT_LENGTH = 3000


def setup_pandasai(model: str) -> None:
    """Set PandasAI's global config: the LLM, no log file, two retries.

    ``save_logs`` is on by default and writes ``pandasai.log`` with the
    questions and data in it, so it is turned off. PandasAI also logs the
    question and the generated code at INFO, which would reach the bot's log,
    so its logger is set to WARNING. LiteLLM reads OPENAI_API_KEY from the
    environment.

    Parameters
    ----------
    model : str
        The OpenAI model, for example ``"gpt-4.1-mini"``.
    """
    llm = LiteLLM(model=model, temperature=0, timeout=60)
    pai.config.set({"llm": llm, "save_logs": False, "verbose": False, "max_retries": 2})
    logging.getLogger("pandasai").setLevel(logging.WARNING)


class GuardedAgent(Agent):
    """A PandasAI agent that checks every query before it runs.

    ``queries`` holds the queries of the last run, in order. A query that
    breaks a guardrail raises ``GuardrailError``; PandasAI then retries with
    the error in the prompt, and in the end returns an ``ErrorResponse``.

    Parameters
    ----------
    dataset : EngineDataset
        The one view the agent may query.
    """

    def __init__(self, dataset: EngineDataset):
        super().__init__(dataset["df"])
        self.table_names = {name.lower() for name in dataset["table_names"]}
        self.columns = {name.lower() for name in dataset["columns"]}
        self.time_columns = {name.lower() for name in dataset["time_columns"]}
        self.id_columns = {name.lower() for name in dataset["id_columns"]}
        self.queries: list[str] = []

    def execute_code(self, code: str) -> dict:
        """Check the generated code, then run it, recording only its queries.

        A blocked code raises ``GuardrailError``; PandasAI retries with it.
        """
        self.queries = []
        check_code(code)
        return super().execute_code(code)

    def _execute_sql_query(self, query: str) -> pd.DataFrame:
        """Check the query against the guardrails, then run it.

        This overrides a private PandasAI method (pandasai 3.0.0, pinned):
        it is where the generated code's ``execute_sql_query`` calls land.
        """
        check_sql(
            query, self.table_names, self.id_columns, self.columns, self.time_columns
        )
        result = super()._execute_sql_query(query)
        self.queries.append(query)
        return result


def get_analysis_date(dataset: EngineDataset) -> datetime.date:
    """Look up the last day with data in the view.

    The query is fixed in code from the schema file's ``event_column``, so
    no LLM is involved. It follows the ``analysis_date`` convention in the
    knowledge index.

    Parameters
    ----------
    dataset : EngineDataset
        The view.

    Returns
    -------
    datetime.date
        The analysis date.
    """
    sql = (
        f"SELECT MAX({dataset['event_column']})::date AS analysis_date "
        f"FROM {dataset['view']}"
    )
    value = dataset["df"].execute_sql_query(sql).iloc[0, 0]
    return pd.Timestamp(value).date()


def last_complete_month(analysis_date: datetime.date) -> str:
    """Return the month before the analysis date's month, as "August 2026"."""
    month_end = analysis_date.replace(day=1) - datetime.timedelta(days=1)
    return month_end.strftime("%B %Y")


def dated_question(question: str, analysis_date: datetime.date) -> str:
    """Put the analysis date ahead of the question for PandasAI."""
    return (
        f"The analysis date is {analysis_date.isoformat()}, the last day with "
        "data. Read 'today', 'this month' and 'last month' relative to it, "
        "never CURRENT_DATE or now(). The last complete month is "
        f"{last_complete_month(analysis_date)}.\n"
        f"Question: {question}"
    )


def format_number(value) -> str:
    """Format a number with thousands separators."""
    if isinstance(value, Integral):
        return f"{value:,}"
    value = float(value)
    if value.is_integer():
        return f"{int(value):,}"
    return f"{value:,.4f}".rstrip("0").rstrip(".")


def result_to_text(response) -> str | None:
    """Turn a PandasAI response into the answer text.

    Parameters
    ----------
    response : pandasai.core.response.base.BaseResponse
        What ``Agent.chat`` returned.

    Returns
    -------
    str or None
        The text, or ``None`` when there is no answer to post: an error, a
        chart, a number that isn't finite (NaN from an empty period), an
        empty table, or a result too long to be an aggregate.
    """
    if isinstance(response, NumberResponse):
        if not math.isfinite(float(response.value)):
            return None
        return format_number(response.value)
    if isinstance(response, StringResponse):
        text = str(response.value)
        if len(text) > MAX_TEXT_LENGTH or len(text.splitlines()) > MAX_RESULT_ROWS:
            return None
        return text
    if isinstance(response, DataFrameResponse):
        table = response.value
        if isinstance(table, pd.Series):
            table = table.to_frame()
        # Keep labels in the index as a column: group keys from a groupby, or
        # the column names from df[["a", "b"]].sum(). Only plain row numbers
        # (one unnamed integer level, also after a sort) are dropped.
        row_numbers = table.index.names == [None] and pd.api.types.is_integer_dtype(
            table.index
        )
        if not row_numbers:
            table = table.reset_index()
        text = table.to_string(index=False)
        # An empty table is no answer (a period with no data), like a NaN.
        if table.empty or len(table) > MAX_RESULT_ROWS or len(text) > MAX_TEXT_LENGTH:
            return None
        return f"```\n{text}\n```"
    return None


def make_engine(datasets: dict[str, EngineDataset], agent_factory=GuardedAgent):
    """Return the ``engine_fn`` the graph calls for each answered question.

    Parameters
    ----------
    datasets : dict of str to EngineDataset
        The v1 views, from ``load_datasets``.
    agent_factory : callable, optional
        Takes a dataset and returns an agent. Tests pass a fake.

    Returns
    -------
    callable
        Takes the question and the view and returns an ``EngineResult``. It
        raises for an unknown view or a failed LLM or database call; the
        graph turns that into the couldn't-answer reply.

    Raises
    ------
    Exception
        If a database call fails: each view's analysis date is looked up
        here, once, so a bad login stops the bot at startup. The data is a
        fixed snapshot, so the date doesn't change while the bot runs.
    """
    analysis_dates = {view: get_analysis_date(d) for view, d in datasets.items()}

    def engine(question: str, view: str) -> EngineResult:
        """Answer the question on the view, with a fresh agent."""
        dataset = datasets[view]
        analysis_date = analysis_dates[view]
        assumptions = [
            f"The data runs to {analysis_date.isoformat()}, so the last complete "
            f"month is {last_complete_month(analysis_date)}."
        ]
        # A fresh agent per question: no memory between questions or threads.
        agent = agent_factory(dataset)
        response = agent.chat(dated_question(question, analysis_date))
        text = result_to_text(response)
        query = ";\n".join(agent.queries)
        # No query ran: the number didn't come from the database (the
        # generated code made it up).
        if not agent.queries:
            text = None
        # A secret in the answer or the query (generated code can put one in
        # a SQL string): post nothing of either.
        if contains_secret(f"{text or ''}\n{query}"):
            text, query = None, ""
        return {
            "ok": text is not None,
            "result": text or "",
            "query": query,
            "assumptions": assumptions,
        }

    return engine
