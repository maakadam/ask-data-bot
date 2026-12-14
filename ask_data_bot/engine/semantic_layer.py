"""The semantic layer for the Engine: one PandasAI dataset per v1 table.

Built from the table files in ``knowledge/tables/``, shared with Triage. The
read-only login is added in memory only: ``pai.create`` is not used, as it
would write the password to disk.
"""

from typing import TypedDict

import pandas as pd
from pandasai.data_loader.semantic_layer_schema import SemanticLayerSchema
from pandasai.data_loader.sql_loader import SQLDatasetLoader

from ask_data_bot.triage.index import load_tables


class EngineDataset(TypedDict):
    """One v1 table, ready for the Engine.

    ``name`` is PandasAI's dataset name, which its SQL uses (``payments``);
    ``table_names`` are the names a query may use for the table.
    """

    view: str
    name: str
    df: object
    table_names: set[str]
    id_columns: set[str]
    time_columns: set[str]
    joins: list[dict]


def build_description(table: dict) -> str:
    """Build the description PandasAI shows the LLM: description, measures, rules.

    Only this table's own rules: the general ones are said once, with the
    question (``dated_question``). The ``notes`` are for people and aren't sent.
    """
    lines = [" ".join(table["description"].split())]
    lines.append("Measures (use these definitions):")
    for measure in table["measures"]:
        definition = " ".join(measure["definition"].split())
        lines.append(f"- {measure['name']} = {definition}")
    if table.get("rules"):
        lines.append("Rules:")
        lines.extend(f"- {rule}" for rule in table["rules"])
    return "\n".join(lines)


def load_datasets(connection: dict) -> dict[str, EngineDataset]:
    """Build one dataset per v1 table. Nothing is read from the database yet.

    Parameters
    ----------
    connection : dict
        The read-only database connection.

    Returns
    -------
    dict of str to EngineDataset
        Keyed by the full table name, for example ``"public.payments"``.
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
        # PandasAI puts 5 rows in every prompt; an empty sample keeps data out.
        # A private attribute of pandasai 3.0.0 (pinned), returned by head().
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
