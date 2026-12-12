"""The knowledge index: the short list of data we have, read by the Router.

The index is copied from ai-analyst-start (see ``knowledge/beam/README.md``).
Which of its tables v1 answers from is set here, in ``V1_VIEWS``.
"""

from pathlib import Path

import yaml

INDEX_PATH = Path(__file__).parent.parent / "knowledge" / "beam" / "index.yaml"

# The views v1 answers from. Every other table in the index is "not in the bot yet".
V1_VIEWS = ("public.payments", "public.users")

# Matching notes the copied index can't carry, one line per known trap.
# The index's descriptions point churn to public.payments, but churn needs the
# plan from public.subscriptions.
V1_NOTES = (
    "Churn, churn rate, renewals and plans need public.subscriptions, even "
    "where a description points to public.payments.",
)

# What v1 answers, in plain words, added to every refusal. Written by hand from
# the descriptions of the V1_VIEWS; no table names, since it goes to Slack. Not in
# the Router prompt, so the LLM never sees which tables v1 answers from.
V1_SUGGESTION = (
    "You can ask about revenue, payments and payment methods, or signups by "
    "country or signup device."
)


def load_index(path: Path = INDEX_PATH) -> list[dict]:
    """Read the tables from the knowledge index.

    Parameters
    ----------
    path : pathlib.Path, optional
        The index file. Defaults to the copied Beam index.

    Returns
    -------
    list of dict
        One dict per table, each with at least ``table`` and ``description``.

    Raises
    ------
    ValueError
        If a view in ``V1_VIEWS`` is missing from the index.
    """
    with open(path, encoding="utf-8") as file:
        tables = yaml.safe_load(file)["tables"]
    names = {table["table"] for table in tables}
    missing = [view for view in V1_VIEWS if view not in names]
    if missing:
        raise ValueError(f"Views missing from the knowledge index: {missing}")
    return tables


def describe_tables(tables: list[dict]) -> str:
    """List every table, one line each, for the Router prompt.

    The list doesn't say which tables are in v1: the Router only matches the
    question to tables, and code decides the route.

    Parameters
    ----------
    tables : list of dict
        The tables from ``load_index``.

    Returns
    -------
    str
        Lines of the form ``- schema.table: description``.
    """
    lines = []
    for table in tables:
        description = " ".join(str(table["description"]).split())
        lines.append(f"- {table['table']}: {description}")
    return "\n".join(lines)
