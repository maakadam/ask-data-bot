"""The semantic layer for the Engine: one PandasAI dataset per v1 table.

Each v1 table has one file in ``knowledge/tables/`` (``load_tables``), shared
with Triage and written by hand. It holds a PandasAI v3 schema plus our own
keys; the description PandasAI shows the LLM is built here from the file's
description, measures and rules. The files hold no connection: the read-only
login is added here, from env vars, and stays in memory. ``pai.create`` is not
used: it would write the schema, password included, to disk.
"""

from typing import TypedDict

import pandas as pd
from pandasai.data_loader.semantic_layer_schema import SemanticLayerSchema
from pandasai.data_loader.sql_loader import SQLDatasetLoader

from ask_data_bot.triage.index import load_tables


class EngineDataset(TypedDict):
    """One v1 table, ready for the Engine.

    ``df`` is the PandasAI dataframe (or a fake in tests). ``name`` is
    PandasAI's dataset name, which its SQL uses (``payments``). ``table_names``
    are the names a query may use for the table: the dataset name and the
    full table name.
    ``id_columns`` are the ID columns, which a query may only count in its
    output. ``time_columns`` are the timestamp columns, which a query may not
    group by raw. ``joins`` are the joins from this table, as in its file.
    """

    view: str
    name: str
    df: object
    table_names: set[str]
    id_columns: set[str]
    time_columns: set[str]
    joins: list[dict]


def build_description(table: dict) -> str:
    """Build the description PandasAI shows the LLM, from a table file.

    Parameters
    ----------
    table : dict
        A table from ``load_tables``.

    Returns
    -------
    str
        The file's description, a Measures section with one ``- name =
        definition`` line per measure, then the file's rules and notes.
    """
    lines = [" ".join(table["description"].split())]
    lines.append("Measures (use these definitions):")
    for measure in table["measures"]:
        definition = " ".join(measure["definition"].split())
        lines.append(f"- {measure['name']} = {definition}")
    return "\n".join(lines) + "\n" + table["rules"]


def load_datasets(connection: dict) -> dict[str, EngineDataset]:
    """Build one dataset per v1 table. Nothing is read from the database yet.

    Parameters
    ----------
    connection : dict
        The read-only database connection: host, port, user, password and
        database.

    Returns
    -------
    dict of str to EngineDataset
        The datasets, keyed by the full table name, for example
        ``"public.payments"``.
    """
    datasets = {}
    for data in load_tables():
        view = data["table"]
        data["source"]["connection"] = connection
        data["description"] = build_description(data)
        # PandasAI ignores the keys it doesn't know: table, summary, measures,
        # rules, joins and the columns' role.
        schema = SemanticLayerSchema(**data)
        df = SQLDatasetLoader(schema, f"beam/{schema.name}").load()
        # PandasAI puts the first 5 rows of the view in every prompt. An empty
        # sample keeps all data out of the prompt: the LLM sees only the column
        # names here, and their types and allowed values in the schema. This
        # sets a private attribute (pandasai 3.0.0, pinned), which
        # VirtualDataFrame.head() returns instead of querying the database.
        df._head = pd.DataFrame(columns=[column.name for column in schema.columns])
        datasets[view] = {
            "view": view,
            "name": schema.name,
            "df": df,
            "table_names": {schema.name, view},
            "id_columns": {c["name"] for c in data["columns"] if c.get("role") == "id"},
            "time_columns": {
                c["name"] for c in data["columns"] if c["type"] == "datetime"
            },
            "joins": data.get("joins", []),
        }
    return datasets
