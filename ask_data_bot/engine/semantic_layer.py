"""The semantic layer for the Engine: one PandasAI dataset per v1 view.

Each view has a PandasAI v3 schema file in ``engine/schemas/``, written by hand
for v1. The files hold no connection: the read-only login is added here, from
env vars, and stays in memory. ``pai.create`` is not used: it would write the
schema, password included, to disk.
"""

from pathlib import Path
from typing import TypedDict

import pandas as pd
import yaml
from pandasai.data_loader.semantic_layer_schema import SemanticLayerSchema
from pandasai.data_loader.sql_loader import SQLDatasetLoader

from ask_data_bot.triage.index import V1_VIEWS

SCHEMA_DIR = Path(__file__).parent / "schemas"


class EngineDataset(TypedDict):
    """One v1 view, ready for the Engine.

    ``df`` is the PandasAI dataframe (or a fake in tests). ``table_names`` are
    the names a query may use for the view: PandasAI's dataset name and the
    full view name. ``columns`` are the view's columns, the only ones a query
    may use. ``id_columns`` are the ID columns, which a query may only count.
    ``time_columns`` are the timestamp columns, which a query may only group
    by day or coarser. ``event_column`` sets the analysis date.
    """

    view: str
    df: object
    table_names: set[str]
    columns: set[str]
    id_columns: set[str]
    time_columns: set[str]
    event_column: str


def load_schema_file(view: str) -> dict:
    """Read a view's schema file.

    Parameters
    ----------
    view : str
        The view, for example ``"public.payments"``.

    Returns
    -------
    dict
        The schema file as a dict, with our own keys (``event_column``, and
        ``role`` on the columns) still in it.
    """
    path = SCHEMA_DIR / f"{view.split('.')[-1]}.yaml"
    with open(path, encoding="utf-8") as file:
        return yaml.safe_load(file)


def load_datasets(connection: dict) -> dict[str, EngineDataset]:
    """Build one dataset per v1 view. Nothing is read from the database yet.

    Parameters
    ----------
    connection : dict
        The read-only database connection: host, port, user, password and
        database.

    Returns
    -------
    dict of str to EngineDataset
        The datasets, keyed by view.
    """
    datasets = {}
    for view in V1_VIEWS:
        data = load_schema_file(view)
        data["source"]["connection"] = connection
        # PandasAI ignores the keys it doesn't know (event_column, role).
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
            "df": df,
            "table_names": {schema.name, view},
            "columns": {c["name"] for c in data["columns"]},
            "id_columns": {c["name"] for c in data["columns"] if c.get("role") == "id"},
            "time_columns": {
                c["name"] for c in data["columns"] if c["type"] == "datetime"
            },
            "event_column": data["event_column"],
        }
    return datasets
