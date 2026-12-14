"""The v1 tables: one file per table, read by both Triage and the Engine.

Each file in ``knowledge/tables/`` holds all we know about one table (see its
README.md): the summary, measures and columns Triage matches on, and the
PandasAI schema the Engine queries with. The files in the folder are the v1
tables. Read here rather than in engine/semantic_layer.py, which imports this
module and PandasAI.
"""

from pathlib import Path

import yaml

TABLES_DIR = Path(__file__).parent.parent / "knowledge" / "tables"

# Matching notes the table files can't carry, one line per known trap found in
# testing. Empty for now: the churn note went with item 10 (docs/MVP.md, Triage).
V1_NOTES: tuple[str, ...] = ()


def load_tables(tables_dir: Path = TABLES_DIR) -> list[dict]:
    """Read the v1 tables: one per file, in file-name order.

    Parameters
    ----------
    tables_dir : pathlib.Path, optional
        The folder of table files. Defaults to ``knowledge/tables``.

    Returns
    -------
    list of dict
        One dict per table file, as written, with at least ``table``,
        ``summary``, ``measures`` and ``columns``.
    """
    tables = []
    for path in sorted(tables_dir.glob("*.yaml")):
        with open(path, encoding="utf-8") as file:
            tables.append(yaml.safe_load(file))
    return tables


def one_line(text: str) -> str:
    """Join a description onto one line, with single spaces."""
    return " ".join(str(text).split())


def describe_tables(tables: list[dict]) -> str:
    """List every table for the Router prompt, with its measures and columns.

    Each table gets one line, then one indented line per measure (with its
    definition, the Engine's own), per column and per join from it, so the
    LLM can see what data the table holds and which tables connect.

    Parameters
    ----------
    tables : list of dict
        The tables from ``load_tables``.

    Returns
    -------
    str
        Lines of the form ``- schema.table: summary``, each table followed by
        ``  Measures:``, lines of the form ``  - measure: definition``,
        ``  Columns:``, lines of the form ``  - column: description``, and for
        a table with joins ``  Joins:`` and lines of the form
        ``  - column → schema.table.column``.
    """
    lines = []
    for table in tables:
        lines.append(f"- {table['table']}: {one_line(table['summary'])}")
        lines.append("  Measures:")
        for measure in table["measures"]:
            lines.append(f"  - {measure['name']}: {one_line(measure['definition'])}")
        lines.append("  Columns:")
        for column in table["columns"]:
            lines.append(f"  - {column['name']}: {one_line(column['description'])}")
        if table.get("joins"):
            lines.append("  Joins:")
            for join in table["joins"]:
                lines.append(f"  - {join['column']} → {join['to']}")
    return "\n".join(lines)
