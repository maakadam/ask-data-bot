"""Tests for the Engine semantic layer: the schema files and load_datasets.

Offline: the datasets are built, but nothing connects to the database.
"""

import re
from datetime import timedelta


from ask_data_bot.config import ANALYSIS_DATE
from ask_data_bot.engine.semantic_layer import build_description, load_datasets
from ask_data_bot.triage.index import load_tables

PAYMENTS = {"payments", "public.payments"}

# Made-up connection values: nothing connects in these tests.
FAKE_CONNECTION = {
    "host": "db.invalid",
    "port": 5432,
    "user": "reader",
    "password": "not-a-password",
    "database": "beam",
}


def test_load_datasets_builds_one_dataset_per_v1_table():
    # The five public table files (test_triage checks the list).
    datasets = load_datasets(FAKE_CONNECTION)

    assert set(datasets) == {table["table"] for table in load_tables()}
    payments = datasets["public.payments"]
    assert payments["table_names"] == PAYMENTS
    assert payments["id_columns"] == {"payment_id", "subscription_id"}
    assert datasets["public.users"]["id_columns"] == {"user_id"}
    assert payments["time_columns"] == {"payment_date"}
    assert datasets["public.users"]["time_columns"] == {"signup_date"}
    assert payments["name"] == "payments"
    # Joins come from the table files (test_triage checks those).
    for table in load_tables():
        assert datasets[table["table"]]["joins"] == table.get("joins", [])


def test_schema_has_columns_and_measures():
    schema = load_datasets(FAKE_CONNECTION)["public.payments"]["df"].schema

    assert schema.name == "payments"
    # Bare name: PandasAI 3.0.0 would quote "public.payments" as one identifier.
    assert schema.source.table == "payments"
    assert schema.source.connection.host == "db.invalid"
    types = {column.name: column.type for column in schema.columns}
    assert types == {
        "payment_id": "integer",
        "subscription_id": "integer",
        "payment_date": "datetime",
        "amount_usd": "float",
        "method": "string",
    }
    assert "paying_subscriptions = COUNT(DISTINCT subscription_id)" in (
        schema.description
    )
    # The join keys go with the question, only for the tables in it, so the
    # description names no other table's column. Renewal measures are left out.
    assert "subscriptions.subscription_id" not in schema.description
    assert "renewal" not in schema.description


def test_description_has_every_measure_of_the_table_file():
    # Triage and the Engine read the measures from one file, so the measure
    # Triage matches is the one the Engine defines.
    datasets = load_datasets(FAKE_CONNECTION)
    for table in load_tables():
        description = datasets[table["table"]]["df"].schema.description
        assert description.startswith(table["description"].strip() + "\n")
        for measure in table["measures"]:
            definition = " ".join(measure["definition"].split())
            assert f"\n- {measure['name']} = {definition}\n" in description + "\n"
        # Only the table's own rules; the notes are for people.
        for rule in table.get("rules", []):
            assert f"\n- {rule}" in description
        for note in table.get("notes", []):
            assert note not in description


def test_build_description_puts_measures_between_description_and_rules():
    table = {
        "description": "One row per made-up thing.",
        "measures": [{"name": "things", "definition": "COUNT(thing_id)\n of it."}],
        "rules": ["Always filter on made_at."],
        "notes": ["A made-up note for people."],
    }
    assert build_description(table) == (
        "One row per made-up thing.\n"
        "Measures (use these definitions):\n"
        "- things = COUNT(thing_id) of it.\n"
        "Rules:\n- Always filter on made_at."
    )


def test_build_description_without_rules_has_no_rules_heading():
    table = {
        "description": "One row per made-up thing.",
        "measures": [{"name": "things", "definition": "COUNT(thing_id)."}],
    }
    assert "Rules:" not in build_description(table)


def test_schema_descriptions_leave_the_general_rules_to_the_question():
    # The rules for every table are said once, with the question
    # (dated_question), not repeated in each table's description.
    for dataset in load_datasets(FAKE_CONNECTION).values():
        description = dataset["df"].schema.description
        assert "Return only aggregates" not in description
        assert "no WITH" not in description and "no window" not in description


def test_schema_descriptions_have_no_double_quotes():
    # PandasAI puts the description inside a double-quoted attribute.
    for dataset in load_datasets(FAKE_CONNECTION).values():
        assert '"' not in dataset["df"].schema.description


def test_prompt_sample_has_column_names_and_no_rows():
    # head() is what PandasAI puts in the prompt. It must not query the
    # database (db.invalid would fail) or hold any data.
    for dataset in load_datasets(FAKE_CONNECTION).values():
        df = dataset["df"]
        sample = df.head()
        assert sample.empty
        assert list(sample.columns) == [column.name for column in df.schema.columns]


def test_every_schema_names_its_ids_and_reads_its_own_table():
    for view, dataset in load_datasets(FAKE_CONNECTION).items():
        schema = dataset["df"].schema
        # Bare name, the index table's own: the role's search_path is public.
        assert schema.source.table == view.split(".")[1], view
        assert dataset["table_names"] == {schema.name, view}, view
        assert dataset["id_columns"], view


def test_dates_in_the_schema_rules_are_the_analysis_date():
    # The schema files write the day after the analysis date as a literal
    # (sessions, subscriptions, trials). Catches a move of ANALYSIS_DATE.
    day_after = (ANALYSIS_DATE + timedelta(days=1)).isoformat()
    found = 0
    for dataset in load_datasets(FAKE_CONNECTION).values():
        for literal in re.findall(
            r"DATE '([0-9-]+)'", dataset["df"].schema.description
        ):
            assert literal == day_after
            found += 1
    assert found, "no date literal found: the test would check nothing"
