"""The Reasoner: PandasAI v3 answers the question on the tables Triage named.

Every query PandasAI writes goes through the Engine guardrails before it runs.
"""

import logging
import math
from datetime import timedelta

import pandas as pd
import pandasai as pai
import sqlglot
from pandasai import Agent
from pandasai.core.response import (
    DataFrameResponse,
    ErrorResponse,
    NumberResponse,
    StringResponse,
)
from pandasai_litellm.litellm import LiteLLM
from sqlglot import exp

from ask_data_bot.config import ANALYSIS_DATE, last_complete_month
from ask_data_bot.engine.guardrails import (
    GuardrailError,
    check_sql,
    without_comments,
)
from ask_data_bot.engine.semantic_layer import EngineDataset
from ask_data_bot.graph import EngineResult


def setup_pandasai(model: str) -> None:
    """Set PandasAI's global config: the LLM, no log file, two retries.

    ``pandasai.log`` and PandasAI's INFO logs would hold questions and data,
    so both are off.
    """
    llm = LiteLLM(model=model, temperature=0, timeout=60)
    pai.config.set({"llm": llm, "save_logs": False, "verbose": False, "max_retries": 2})
    logging.getLogger("pandasai").setLevel(logging.WARNING)


def error_tag(error: Exception) -> str:
    """Name a failed run's error in one word, for the log.

    The guardrail rule it broke, else the error's type. PandasAI wraps the
    generated code's error in a ``CodeExecutionError``. Never the message:
    a database error can quote data.
    """
    cause = error.__cause__ or error
    if isinstance(cause, GuardrailError):
        return cause.rule
    return type(cause).__name__


class GuardedAgent(Agent):
    """A PandasAI agent that checks every query before it runs.

    ``queries`` holds the last run's queries and ``last_result`` what the last
    one returned. A ``GuardrailError`` makes PandasAI retry with the error.
    ``tries`` counts the runs of generated code and ``errors`` names each
    failed run's error (``error_tag``), for the log.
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
        self.tries = 0
        self.errors: list[str] = []

    def execute_code(self, code: str) -> dict:
        """Run the generated code with a fresh query list, and note a failure.

        So a failed try's queries don't count. Only the queries are checked,
        not the code.
        """
        self.queries = []
        self.last_result = None
        self.tries += 1
        try:
            return super().execute_code(code)
        except Exception as error:
            self.errors.append(error_tag(error))
            raise

    def _execute_sql_query(self, query: str) -> pd.DataFrame:
        """Check the query against the guardrails, then run it without comments.

        Overrides a private method of pandasai 3.0.0 (pinned), where every
        ``execute_sql_query`` call from the generated code lands. The query
        kept for the reply is the one that ran.
        """
        check_sql(
            query, self.table_names, self.id_columns, self.time_columns, self.join_keys
        )
        query = without_comments(query)
        result = super()._execute_sql_query(query)
        self.queries.append(query)
        self.last_result = result
        return result


def joins_between(datasets: list[EngineDataset]) -> list[tuple[str, str, str]]:
    """Return ``(left column, right column, kind)`` for each join among the tables.

    Columns use PandasAI's dataset names, as its SQL does.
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


def join_path(start: str, targets: set[str], neighbours: dict) -> list[str]:
    """Return the shortest chain of joined tables from ``start`` to any target.

    ``start`` first, the target last; empty if no chain of joins reaches one.
    """
    paths = {start: [start]}
    queue = [start]
    for table in queue:
        if table in targets:
            return paths[table]
        for other in sorted(neighbours.get(table, ())):
            if other not in paths:
                paths[other] = paths[table] + [other]
                queue.append(other)
    return []


def with_connecting_tables(
    tables: list[str], datasets: dict[str, EngineDataset]
) -> list[str]:
    """Add the tables needed to join the named ones, from the table files' joins.

    Payments joins users only through subscriptions, so payments and users
    get subscriptions too. Each named table is linked to the ones before it by
    the shortest chain of joins; a table no chain reaches stays on its own.
    """
    neighbours = {view: set() for view in datasets}
    for view, dataset in datasets.items():
        for join in dataset["joins"]:
            other = join["to"].rsplit(".", 1)[0]
            if other in neighbours:
                neighbours[view].add(other)
                neighbours[other].add(view)
    linked = list(tables[:1])
    for table in tables[1:]:
        path = join_path(table, set(linked), neighbours)
        linked += [name for name in path or [table] if name not in linked]
    return list(tables) + [name for name in linked if name not in tables]


def queried_names(queries: list[str]) -> set[str]:
    """Return the bare table names the queries read, in lower case."""
    return {
        table.name.lower()
        for query in queries
        for statement in sqlglot.parse(query)
        if statement
        for table in statement.find_all(exp.Table)
    }


def join_keys(datasets: list[EngineDataset]) -> set[frozenset[str]]:
    """Return the joins between the given tables as pairs, for the guardrail."""
    return {
        frozenset((left.lower(), right.lower()))
        for left, right, _ in joins_between(datasets)
    }


def join_lines(datasets: list[EngineDataset]) -> list[str]:
    """List the joins between the given tables, one line each, for the question."""
    return [
        f"- {left} = {right} ({kind.replace('_', ' ')})"
        for left, right, kind in joins_between(datasets)
    ]


def dated_question(
    question: str,
    assumptions: list[str] | None = None,
    joins: list[str] | None = None,
) -> str:
    """Put the date, SQL rules, joins and assumptions ahead of the question.

    The rules that hold for every table are said here once; each table's
    description has only its own (``build_description``). ``joins`` is
    ``None`` for one table; an empty list means several tables with no join
    between them.
    """
    day_after = (ANALYSIS_DATE + timedelta(days=1)).isoformat()
    lines = [
        f"The analysis date is {ANALYSIS_DATE.isoformat()}, the last day with "
        "data. Read 'today', 'this month' and 'last month' relative to it, "
        "never CURRENT_DATE or now(). The last complete month is "
        f"{last_complete_month()}.",
        # PandasAI 3.0's output_type takes one type only, so it is said here.
        "Answer with a number, a text or a table, never a chart or plot.",
        "SQL rules:",
        "- A period includes its start and excludes its end: date >= start AND "
        "date < end.",
        "- Count only what happened by the analysis date (payments, signups, "
        f"sessions, starts): date < DATE '{day_after}'. A later end_date is a "
        "scheduled end: still active.",
        "- Return only aggregates, never single rows. IDs only inside COUNT.",
        "- Never group by a raw timestamp: use DATE_TRUNC('month', date), "
        "date::date or EXTRACT(YEAR FROM date).",
        "- WITH and window functions are fine.",
        "- Give a rate or share as a percent, 100.0 * part / whole (53.32, not "
        "0.5332), in a column whose name ends in _pct.",
    ]
    if joins:
        lines.append("Join the tables only on these keys:")
        lines.extend(joins)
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
    """Return the number, text or table in a PandasAI response.

    ``None`` for an error, a chart or a blank text (the reply would show
    nothing). No length cap, and NaN or an empty table pass on: Output replies
    "No data for that period."
    """
    if isinstance(response, NumberResponse):
        return response.value
    if isinstance(response, StringResponse):
        text = str(response.value)
        return text if text.strip() else None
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
    """Return the column name a single number keeps, or ``None`` to show it bare.

    Only when exactly one query ran and returned that one cell, maybe rounded
    by the generated code (53.317 shown as 53.32): a number worked out in
    Python would otherwise show under the wrong name.
    """
    if len(queries) != 1 or last_result is None or last_result.shape != (1, 1):
        return None
    try:
        cell, value = float(last_result.iat[0, 0]), float(value)
    except (TypeError, ValueError):
        return None
    same = any(math.isclose(round(cell, digits), value) for digits in range(11))
    return str(last_result.columns[0]) if same else None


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
        ``engine(question, tables, assumptions) -> EngineResult``, with
        ``log``: the tables it added, the tries, their errors and, without an
        answer, why. The Engine works on the tables and the ones that connect
        them (``with_connecting_tables``), and returns them all. It raises
        for an unknown table or a failed LLM or database call; the graph turns
        that into the couldn't-answer reply.
    """

    def engine(
        question: str, tables: list[str], assumptions: list[str]
    ) -> EngineResult:
        """Answer the question on the tables, with a fresh agent."""
        named = list(tables)
        tables = with_connecting_tables(named, datasets)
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
        log = {
            "added": ",".join(tables[len(named) :]) or "-",
            "tries": agent.tries,
            "errors": ",".join(agent.errors) or "-",
        }
        if isinstance(response, ErrorResponse):
            log["why"] = "error_response"  # every try failed
        elif not agent.queries:
            log["why"] = "no_query"
        elif result is None:
            log["why"] = "chart_or_blank"
        # No query ran: the number didn't come from the database (the
        # generated code made it up).
        if not agent.queries:
            result = None
        return {
            "ok": result is not None,
            "label": "🔍",
            "result": "" if result is None else result,
            "query": query,
            # Triage's tables, and an added one only if a query read it.
            "tables": named
            + [
                table
                for table in tables[len(named) :]
                if datasets[table]["name"] in queried_names(agent.queries)
            ],
            # The analysis date is in the answer's footer, not an assumption.
            "assumptions": [],
            "log": log,
        }

    return engine
