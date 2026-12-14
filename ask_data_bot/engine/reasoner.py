"""The Reasoner: PandasAI v3 answers the question on the table Triage named.

It gets Triage's rewritten question and assumptions. Every query PandasAI
writes goes through the Engine guardrails before it runs, and runs read-only.
The analysis date goes ahead of the question, so "last month" means the last
complete month in the data.
"""

import logging
import math

import pandas as pd
import pandasai as pai
from pandasai import Agent
from pandasai.core.response import (
    DataFrameResponse,
    NumberResponse,
    StringResponse,
)
from pandasai_litellm.litellm import LiteLLM

from ask_data_bot.config import ANALYSIS_DATE, last_complete_month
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

    ``queries`` holds the queries of the last run, in order, and
    ``last_result`` what the last query returned. A query that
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
        self.last_result: pd.DataFrame | None = None

    def execute_code(self, code: str) -> dict:
        """Check the generated code, then run it, recording only its queries.

        A blocked code raises ``GuardrailError``; PandasAI retries with it.
        """
        self.queries = []
        self.last_result = None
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
        self.last_result = result
        return result


def dated_question(question: str, assumptions: list[str] | None = None) -> str:
    """Put the analysis date and Triage's assumptions ahead of the question.

    Parameters
    ----------
    question : str
        The question as Triage rewrote it.
    assumptions : list of str, optional
        How Triage read unclear words; the answer follows the same readings.

    Returns
    -------
    str
        The text PandasAI gets.
    """
    lines = [
        f"The analysis date is {ANALYSIS_DATE.isoformat()}, the last day with "
        "data. Read 'today', 'this month' and 'last month' relative to it, "
        "never CURRENT_DATE or now(). The last complete month is "
        f"{last_complete_month()}."
    ]
    if assumptions:
        lines.append("Read the question with these assumptions:")
        lines.extend(f"- {item}" for item in assumptions)
    lines.append(f"Question: {question}")
    return "\n".join(lines)


def raw_result(response):
    """Take the raw answer out of a PandasAI response.

    Output turns it into text (``output/formatter.py``).

    Parameters
    ----------
    response : pandasai.core.response.base.BaseResponse
        What ``Agent.chat`` returned.

    Returns
    -------
    int, float, str, pandas.DataFrame or None
        The number, text or table, or ``None`` when there is no answer to
        post: an error, a chart, a number that isn't finite (NaN from an
        empty period), an empty table, or a result too long to be an
        aggregate.
    """
    if isinstance(response, NumberResponse):
        if not math.isfinite(float(response.value)):
            return None
        return response.value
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
        # Only to check the length; Output makes the text that is posted.
        text = table.to_string(index=False)
        # An empty table is no answer (a period with no data), like a NaN; so
        # is one whose cells are all empty (a SUM over no rows gives NULL).
        if table.empty or table.isna().all(axis=None):
            return None
        if len(table) > MAX_RESULT_ROWS or len(text) > MAX_TEXT_LENGTH:
            return None
        return table
    return None


def number_name(value, queries: list[str], last_result) -> str | None:
    """Return the name a single number keeps, or ``None`` to show it bare.

    The name is the column of the query that gave the number: only when
    exactly one query ran, it returned one cell, and that cell is the number.
    A number worked out in Python (a ratio of two queries, a ``len``) would
    otherwise show under the wrong name.

    Parameters
    ----------
    value : number
        The number PandasAI returned.
    queries : list of str
        The queries that ran.
    last_result : pandas.DataFrame or None
        What the last query returned.

    Returns
    -------
    str or None
        The column name, or ``None``.
    """
    if len(queries) != 1 or last_result is None or last_result.shape != (1, 1):
        return None
    try:
        same = math.isclose(float(last_result.iat[0, 0]), float(value))
    except (TypeError, ValueError):
        return None
    return str(last_result.columns[0]) if same else None


def result_as_text(result) -> str:
    """Return a plain text copy of a raw result, for the checks only."""
    if result is None:
        return ""
    if isinstance(result, pd.DataFrame):
        return result.to_string(index=False)
    return str(result)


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
        Takes the rewritten question, the tables and Triage's assumptions,
        and returns an ``EngineResult``. It raises for more than one table, a
        table not loaded or a failed LLM or database call; the graph turns
        that into the couldn't-answer reply.
    """

    def engine(
        question: str, tables: list[str], assumptions: list[str]
    ) -> EngineResult:
        """Answer the question on the one table, with a fresh agent."""
        # One table per question until backlog item 17 (joins); Triage's
        # code refuses more, so this is only a backstop.
        if len(tables) != 1:
            raise ValueError(f"The Engine reads one table, got {tables!r}")
        dataset = datasets[tables[0]]
        # A fresh agent per question: no memory between questions or threads.
        agent = agent_factory(dataset)
        response = agent.chat(dated_question(question, assumptions))
        result = raw_result(response)
        query = ";\n".join(agent.queries)
        # A number keeps the name of the one cell it came from, for example
        # revenue_usd: Output shows a one-cell table as name: value.
        if result is not None and isinstance(response, NumberResponse):
            name = number_name(result, agent.queries, agent.last_result)
            if name:
                result = pd.DataFrame({name: [result]})
        # No query ran: the number didn't come from the database (the
        # generated code made it up).
        if not agent.queries:
            result = None
        # A secret in the answer or the query (generated code can put one in
        # a SQL string): post nothing of either.
        if contains_secret(f"{result_as_text(result)}\n{query}"):
            result, query = None, ""
        # A blank result is no answer: the reply would show nothing.
        if result is not None and not result_as_text(result).strip():
            result = None
        return {
            "ok": result is not None,
            "label": "🔍",
            "result": "" if result is None else result,
            "query": query,
            "tables": list(tables),
            # The analysis date is in the answer's footer, not an assumption.
            "assumptions": [],
        }

    return engine
