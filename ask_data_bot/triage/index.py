"""The knowledge index: the short list of data we have, read by the Router.

The index is copied from ai-analyst-start (see ``knowledge/beam/README.md``).
Which of its tables the Engine has loaded is set here, in ``V1_VIEWS``.
"""

from pathlib import Path

import yaml

INDEX_PATH = Path(__file__).parent.parent / "knowledge" / "beam" / "index.yaml"

# The Engine's schema files, one per loaded view. Triage only reads their
# columns. Read here rather than through engine/semantic_layer.py, which
# imports this module and PandasAI.
SCHEMA_DIR = Path(__file__).parent.parent / "engine" / "schemas"

# The views the Engine has loaded. Until backlog item 16, code refuses a question
# on any other table (a temporary rule; see check_route in router.py).
V1_VIEWS = ("public.payments", "public.users")

# Matching notes the copied index can't carry, one line per known trap found in
# testing. Empty for now: the churn note went with item 10 (docs/MVP.md, Triage).
V1_NOTES: tuple[str, ...] = ()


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


def load_columns(view: str, schema_dir: Path = SCHEMA_DIR) -> list[tuple[str, str]]:
    """Read a loaded view's columns from its Engine schema file.

    Parameters
    ----------
    view : str
        The view, for example ``"public.users"``.
    schema_dir : pathlib.Path, optional
        The folder of schema files. Defaults to the Engine's.

    Returns
    -------
    list of tuple of (str, str)
        The name and one-line description of each column, in file order.

    Raises
    ------
    FileNotFoundError
        If the view has no schema file.
    """
    path = schema_dir / f"{view.split('.')[-1]}.yaml"
    with open(path, encoding="utf-8") as file:
        columns = yaml.safe_load(file)["columns"]
    return [
        (column["name"], " ".join(str(column["description"]).split()))
        for column in columns
    ]


def describe_tables(tables: list[dict]) -> str:
    """List every table for the Router prompt, with the columns of loaded ones.

    Each table gets one line. A table in ``V1_VIEWS`` also gets one indented
    line per column, from its schema file, so the LLM can see what data the
    table holds. The list doesn't say which tables the Engine has loaded: the
    LLM matches the question to the data we have, and code applies the
    temporary rule.

    Parameters
    ----------
    tables : list of dict
        The tables from ``load_index``.

    Returns
    -------
    str
        Lines of the form ``- schema.table: description``, each loaded table
        followed by lines of the form ``  - column: description``.
    """
    lines = []
    for table in tables:
        description = " ".join(str(table["description"]).split())
        lines.append(f"- {table['table']}: {description}")
        if table["table"] in V1_VIEWS:
            lines.append("  Columns:")
            for name, column_description in load_columns(table["table"]):
                lines.append(f"  - {name}: {column_description}")
    return "\n".join(lines)
