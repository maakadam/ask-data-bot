"""The semantic layer for the Engine: one PandasAI dataset per index table.

Each table in the knowledge index has a PandasAI v3 schema file in
``engine/schemas/``, written by hand for v1. The files hold no connection: the
read-only login is added here, from env vars, and stays in memory.
``pai.create`` is not used: it would write the schema, password included, to
disk.
"""

from pathlib import Path
from typing import TypedDict

import pandas as pd
import yaml
from pandasai.data_loader.semantic_layer_schema import SemanticLayerSchema
from pandasai.data_loader.sql_loader import SQLDatasetLoader

from ask_data_bot.triage.index import load_index

SCHEMA_DIR = Path(__file__).parent / "schemas"


class EngineDataset(TypedDict):
    """One index table, ready for the Engine.

    ``df`` is the PandasAI dataframe (or a fake in tests). ``table_names`` are
    the names a query may use for the table: PandasAI's dataset name and the
    full name of its source (the index name, or for the ml snapshots their
    ``_latest`` view).
    ``id_columns`` are the ID columns, which a query may only count in its
    output. ``time_columns`` are the timestamp columns, which a query may not
    group by raw.
    """

    view: str
    df: object
    table_names: set[str]
    id_columns: set[str]
    time_columns: set[str]


def load_schema_file(view: str) -> dict:
    """Read a table's schema file.

    Parameters
    ----------
    view : str
        The index table, for example ``"public.payments"``.

    Returns
    -------
    dict
        The schema file as a dict, with our own key (``role`` on the columns)
        still in it.
    """
    path = SCHEMA_DIR / f"{view.split('.')[-1]}.yaml"
    with open(path, encoding="utf-8") as file:
        return yaml.safe_load(file)


def load_datasets(connection: dict) -> dict[str, EngineDataset]:
    """Build one dataset per index table. Nothing is read from the database yet.

    Parameters
    ----------
    connection : dict
        The read-only database connection: host, port, user, password and
        database.

    Returns
    -------
    dict of str to EngineDataset
        The datasets, keyed by the index table name.
    """
    datasets = {}
    for view in (table["table"] for table in load_index()):
        data = load_schema_file(view)
        data["source"]["connection"] = connection
        # PandasAI ignores the keys it doesn't know (role).
        schema = SemanticLayerSchema(**data)
        # The path is only a label here, but PandasAI wants hyphens in it,
        # not the underscores of user_activity_metrics. Queries use the name.
        path = f"beam/{schema.name.replace('_', '-')}"
        df = SQLDatasetLoader(schema, path).load()
        # PandasAI puts the first 5 rows of the view in every prompt. An empty
        # sample keeps all data out of the prompt: the LLM sees only the column
        # names here, and their types and allowed values in the schema. This
        # sets a private attribute (pandasai 3.0.0, pinned), which
        # VirtualDataFrame.head() returns instead of querying the database.
        df._head = pd.DataFrame(columns=[column.name for column in schema.columns])
        datasets[view] = {
            "view": view,
            "df": df,
            # The source table with its schema: the index name, except for
            # the ml snapshots, read only through their _latest views. Their
            # base tables keep every snapshot, so a query may not name them.
            "table_names": {
                schema.name,
                f"{view.split('.')[0]}.{schema.source.table}",
            },
            "id_columns": {c["name"] for c in data["columns"] if c.get("role") == "id"},
            "time_columns": {
                c["name"] for c in data["columns"] if c["type"] == "datetime"
            },
        }
    return datasets
