"""The verified lane: three stored metrics, each one fixed SQL query.

Hand-written and checked, so no LLM or SQL guardrail here; only the metric ID
reaches this module. The dates are written into the queries to match
``ANALYSIS_DATE``; a test checks them.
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
    run_query : RunQuery
        Table and SQL → DataFrame, on the read-only role. Tests pass a fake.

    Returns
    -------
    callable
        ``metrics(metric_id) -> EngineResult`` labelled ✅. It raises for an
        unknown ID or a failed database call.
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
