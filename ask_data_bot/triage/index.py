"""The v1 tables: one file each in ``knowledge/tables/``, for Triage and the Engine.

Read here, not in engine/semantic_layer.py, so Triage doesn't load PandasAI.
"""

from pathlib import Path

import yaml

TABLES_DIR = Path(__file__).parent.parent / "knowledge" / "tables"

# Matching notes the table files can't carry, one line per known trap found in
# testing. Empty for now.
V1_NOTES: tuple[str, ...] = ()


def load_tables(tables_dir: Path = TABLES_DIR) -> list[dict]:
    """Read the v1 tables, one dict per file, in file-name order."""
    tables = []
    for path in sorted(tables_dir.glob("*.yaml")):
        with open(path, encoding="utf-8") as file:
            tables.append(yaml.safe_load(file))
    return tables


def one_line(text: str) -> str:
    """Join a description onto one line, with single spaces."""
    return " ".join(str(text).split())


def describe_tables(tables: list[dict]) -> str:
    """List every table for the Router prompt: summary, measures, columns, joins."""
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
