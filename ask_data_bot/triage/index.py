"""The knowledge index: the short list of data we have, read by the Router.

The index is copied from ai-analyst-start (see ``knowledge/beam/README.md``).
The Engine loads its v1 tables (``load_index``), each with a schema file of
its own.
"""

from pathlib import Path

import yaml

INDEX_PATH = Path(__file__).parent.parent / "knowledge" / "beam" / "index.yaml"

# The Engine's schema files, one per index table. Triage only reads their
# columns. Read here rather than through engine/semantic_layer.py, which
# imports this module and PandasAI.
SCHEMA_DIR = Path(__file__).parent.parent / "engine" / "schemas"

# v1 answers only from the base tables in this schema (docs/MVP.md). The
# index also lists marts and ml tables; they are left out here, so the copied
# index stays unedited.
V1_SCHEMA = "public"

# Matching notes the copied index can't carry, one line per known trap found in
# testing. Empty for now: the churn note went with item 10 (docs/MVP.md, Triage).
V1_NOTES: tuple[str, ...] = ()


def load_index(path: Path = INDEX_PATH) -> list[dict]:
    """Read the v1 tables from the knowledge index: those in ``V1_SCHEMA``.

    Parameters
    ----------
    path : pathlib.Path, optional
        The index file. Defaults to the copied Beam index.

    Returns
    -------
    list of dict
        One dict per table, each with at least ``table`` and ``description``.
    """
    with open(path, encoding="utf-8") as file:
        tables = yaml.safe_load(file)["tables"]
    return [t for t in tables if t["table"].split(".")[0] == V1_SCHEMA]


def load_columns(view: str, schema_dir: Path = SCHEMA_DIR) -> list[tuple[str, str]]:
    """Read a table's columns from its Engine schema file.

    Parameters
    ----------
    view : str
        The index table, for example ``"public.users"``.
    schema_dir : pathlib.Path, optional
        The folder of schema files. Defaults to the Engine's.

    Returns
    -------
    list of tuple of (str, str)
        The name and one-line description of each column, in file order.

    Raises
    ------
    FileNotFoundError
        If the table has no schema file.
    """
    path = schema_dir / f"{view.split('.')[-1]}.yaml"
    with open(path, encoding="utf-8") as file:
        columns = yaml.safe_load(file)["columns"]
    return [
        (column["name"], " ".join(str(column["description"]).split()))
        for column in columns
    ]


def describe_tables(tables: list[dict]) -> str:
    """List every table for the Router prompt, with its columns.

    Each table gets one line, then one indented line per column, from its
    schema file, so the LLM can see what data the table holds.

    Parameters
    ----------
    tables : list of dict
        The tables from ``load_index``.

    Returns
    -------
    str
        Lines of the form ``- schema.table: description``, each table
        followed by lines of the form ``  - column: description``.
    """
    lines = []
    for table in tables:
        description = " ".join(str(table["description"]).split())
        lines.append(f"- {table['table']}: {description}")
        lines.append("  Columns:")
        for name, column_description in load_columns(table["table"]):
            lines.append(f"  - {name}: {column_description}")
    return "\n".join(lines)
