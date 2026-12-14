"""The verified lane: three stored metrics, each one fixed SQL query.

The queries are ours, written by hand and checked against the database, so
there is no LLM and no SQL guardrail here (docs/MVP.md, Metrics). Only the
metric ID reaches this module, never the question text. The database comes in
as a function, so tests pass a fake and this module never loads PandasAI.

The dates are written into the queries, from the analysis date in
``config.py`` (data up to 2026-09-24, last complete month August 2026). A test
checks that they still match it.
"""

import math
from typing import Callable

import pandas as pd

from ask_data_bot.graph import EngineResult

# Metric ID -> its table, what it is (for the Triage prompt), how the reply
# reads the question ("I read this as: …", the query's fixed meaning, not the
# LLM's rewrite) and its query. Each query returns one cell, named so the
# reply reads `name: value`.
METRICS = {
    "total_users": {
        "table": "public.users",
        "description": "All user accounts ever created, as one number.",
        "read_as": "Number of user accounts, all time.",
        "sql": "SELECT COUNT(DISTINCT user_id) AS users\nFROM public.users",
    },
    "total_revenue": {
        "table": "public.payments",
        "description": "All revenue to the analysis date, as one number.",
        "read_as": "Total revenue, all time to 2026-09-24.",
        "sql": (
            "SELECT SUM(amount_usd) AS revenue_usd\n"
            "FROM public.payments\n"
            "WHERE payment_date < DATE '2026-09-25'"
        ),
    },
    "revenue_last_month": {
        "table": "public.payments",
        "description": "Revenue in the last complete month, as one number.",
        "read_as": "Total revenue in August 2026.",
        "sql": (
            "SELECT SUM(amount_usd) AS revenue_usd\n"
            "FROM public.payments\n"
            "WHERE payment_date >= DATE '2026-08-01'\n"
            "  AND payment_date < DATE '2026-09-01'"
        ),
    },
}

# Takes the table and the SQL, and returns what the database returned.
RunQuery = Callable[[str, str], pd.DataFrame]


def make_metrics(run_query: RunQuery):
    """Return the ``metrics_fn`` the graph calls for a verified question.

    Parameters
    ----------
    run_query : callable
        Takes the metric's table and its SQL, and returns a DataFrame. In the
        bot it runs on the read-only role through the Engine's connection;
        tests pass a fake.

    Returns
    -------
    callable
        Takes a metric ID and returns an ``EngineResult`` labelled ✅. It
        raises for an unknown ID or a failed database call; the graph turns
        that into the couldn't-answer reply.
    """

    def metrics(metric_id: str) -> EngineResult:
        """Run the stored query of one metric."""
        metric = METRICS[metric_id]
        result = run_query(metric["table"], metric["sql"])
        # One cell with a number in it, or no answer (a NULL from an empty
        # period, or a query that went wrong).
        ok = result.shape == (1, 1)
        if ok:
            try:
                ok = math.isfinite(float(result.iat[0, 0]))
            except (TypeError, ValueError):
                ok = False
        return {
            "ok": ok,
            "label": "✅",
            "result": result if ok else "",
            "query": metric["sql"],
            "tables": [metric["table"]],
            "assumptions": [],
        }

    return metrics
