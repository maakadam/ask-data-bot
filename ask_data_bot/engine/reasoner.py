"""The Reasoner: PandasAI v3 answers the question on the tables Triage named.

It gets Triage's rewritten question and assumptions, one dataframe per table,
and the joins between those tables from the table files. Every query PandasAI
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
from ask_data_bot.engine.guardrails import check_sql
from ask_data_bot.engine.semantic_layer import EngineDataset
from ask_data_bot.graph import EngineResult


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
    datasets : list of EngineDataset
        The tables the agent may query, one dataframe each. A query may use
        any of their names, and their ID and timestamp columns are checked
        together.
    """

    def __init__(self, datasets: list[EngineDataset]):
        super().__init__([dataset["df"] for dataset in datasets])
        self.table_names = {
            name.lower() for dataset in datasets for name in dataset["table_names"]
        }
        self.time_columns = {
            name.lower() for dataset in datasets for name in dataset["time_columns"]
        }
        self.id_columns = {
            name.lower() for dataset in datasets for name in dataset["id_columns"]
        }
        self.join_keys = join_keys(datasets)
        self.queries: list[str] = []
        self.last_result: pd.DataFrame | None = None

    def execute_code(self, code: str) -> dict:
        """Run the generated code, recording only its own queries.

        The code isn't checked (docs/MVP.md, Engine: no code check); only its
        queries are. A retry starts with an empty list, so the queries of a
        failed run don't count.
        """
        self.queries = []
        self.last_result = None
        return super().execute_code(code)

    def _execute_sql_query(self, query: str) -> pd.DataFrame:
        """Check the query against the guardrails, then run it.

        This overrides a private PandasAI method (pandasai 3.0.0, pinned):
        it is where the generated code's ``execute_sql_query`` calls land.
        """
        check_sql(
            query, self.table_names, self.id_columns, self.time_columns, self.join_keys
        )
        result = super()._execute_sql_query(query)
        self.queries.append(query)
        self.last_result = result
        return result


def joins_between(datasets: list[EngineDataset]) -> list[tuple[str, str, str]]:
    """Return the joins between the given tables, from their table files.

    A join is returned only when both its tables are given. PandasAI's SQL
    names a table by its dataset name, so the columns are named that way.

    Parameters
    ----------
    datasets : list of EngineDataset
        The tables of the question.

    Returns
    -------
    list of tuple of (str, str, str)
        For each join, its two columns and its kind, for example
        ``("payments.subscription_id", "subscriptions.subscription_id",
        "many_to_one")``.
    """
    names = {dataset["view"]: dataset["name"] for dataset in datasets}
    joins = []
    for dataset in datasets:
        for join in dataset["joins"]:
            to_table, to_column = join["to"].rsplit(".", 1)
            if to_table in names:
                joins.append(
                    (
                        f"{dataset['name']}.{join['column']}",
                        f"{names[to_table]}.{to_column}",
                        join["kind"],
                    )
                )
    return joins


def join_keys(datasets: list[EngineDataset]) -> set[frozenset[str]]:
    """Return the joins between the given tables as pairs, for the guardrail."""
    return {
        frozenset((left.lower(), right.lower()))
        for left, right, _ in joins_between(datasets)
    }


def join_lines(datasets: list[EngineDataset]) -> list[str]:
    """List the joins between the given tables, for the question.

    Returns
    -------
    list of str
        One line per join, for example ``- payments.subscription_id =
        subscriptions.subscription_id (many to one)``.
    """
    return [
        f"- {left} = {right} ({kind.replace('_', ' ')})"
        for left, right, kind in joins_between(datasets)
    ]


def dated_question(
    question: str,
    assumptions: list[str] | None = None,
    joins: list[str] | None = None,
) -> str:
    """Put the analysis date, the joins and Triage's assumptions ahead of the question.

    Parameters
    ----------
    question : str
        The question as Triage rewrote it.
    assumptions : list of str, optional
        How Triage read unclear words; the answer follows the same readings.
    joins : list of str, optional
        The joins between the question's tables, from ``join_lines``. ``None``
        for one table; an empty list for several tables with no join between
        them, which are then never to be joined.

    Returns
    -------
    str
        The text PandasAI gets.
    """
    lines = [
        f"The analysis date is {ANALYSIS_DATE.isoformat()}, the last day with "
        "data. Read 'today', 'this month' and 'last month' relative to it, "
        "never CURRENT_DATE or now(). The last complete month is "
        f"{last_complete_month()}.",
        # PandasAI 3.0's output_type takes one type only, so it is said here.
        "Answer with a number, a text or a table, never a chart or plot.",
    ]
    if joins:
        lines.append("Join the tables only on these keys:")
        lines.extend(joins)
        # Review finding: two tables joined to the same table repeat rows.
        lines.append(
            "A join to a table with several rows per key repeats rows: when two "
            "tables join the same table, aggregate each on its own first."
        )
    elif joins is not None:
        lines.append(
            "These tables have no join between them: never join them, use one "
            "query per table."
        )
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
        The number, text or table, or ``None`` for an error or a chart. No
        length cap (docs/MVP.md, Engine): Output cuts a long table. A NaN or
        an empty table (a period with no data) is returned as it is, and
        Output replies "No data for that period."
    """
    if isinstance(response, NumberResponse):
        return response.value
    if isinstance(response, StringResponse):
        return str(response.value)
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
        return table
    # A chart (v1 replies are text only) or an error.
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
    """Return a plain text copy of a raw result, for the blank check only."""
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
        The v1 tables, from ``load_datasets``.
    agent_factory : callable, optional
        Takes a list of datasets and returns an agent. Tests pass a fake.

    Returns
    -------
    callable
        Takes the rewritten question, the tables and Triage's assumptions,
        and returns an ``EngineResult``. It raises for no table, a table not
        loaded or a failed LLM or database call; the graph turns that into
        the couldn't-answer reply.
    """

    def engine(
        question: str, tables: list[str], assumptions: list[str]
    ) -> EngineResult:
        """Answer the question on the tables, with a fresh agent."""
        # Triage's code never hands on an answer without tables: a backstop.
        if not tables:
            raise ValueError("The Engine needs at least one table.")
        in_play = [datasets[table] for table in tables]
        # A fresh agent per question: no memory between questions or threads.
        agent = agent_factory(in_play)
        joins = join_lines(in_play) if len(in_play) > 1 else None
        response = agent.chat(dated_question(question, assumptions, joins))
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
        # A blank result is no answer: the reply would show nothing. A NaN
        # ("nan") or an empty table (its header) isn't blank: it is an
        # answer, and Output replies "No data for that period."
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
