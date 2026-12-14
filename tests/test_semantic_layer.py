"""Tests for the Engine semantic layer: the schema files and load_datasets.

Offline: the datasets are built, but nothing connects to the database.
"""

import re
from datetime import timedelta

import pytest

from ask_data_bot.config import ANALYSIS_DATE
from ask_data_bot.engine.guardrails import GuardrailError, check_sql
from ask_data_bot.engine.reasoner import join_lines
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
    # Item 16: the five public base tables load; marts and ml tables never.
    datasets = load_datasets(FAKE_CONNECTION)

    assert set(datasets) == {table["table"] for table in load_tables()}
    assert set(datasets) == {
        "public.payments",
        "public.users",
        "public.sessions",
        "public.subscriptions",
        "public.trials",
    }
    payments = datasets["public.payments"]
    assert payments["table_names"] == PAYMENTS
    assert payments["id_columns"] == {"payment_id", "subscription_id"}
    assert datasets["public.users"]["id_columns"] == {"user_id"}
    assert payments["time_columns"] == {"payment_date"}
    assert datasets["public.users"]["time_columns"] == {"signup_date"}
    assert payments["name"] == "payments"
    assert datasets["public.users"]["joins"] == []


def test_region_question_gets_the_joins_from_the_table_files():
    # Revenue by region (item 17's hand check): payments to subscriptions to users.
    datasets = load_datasets(FAKE_CONNECTION)
    tables = ["public.payments", "public.subscriptions", "public.users"]

    lines = join_lines([datasets[table] for table in tables])

    assert lines == [
        "- payments.subscription_id = subscriptions.subscription_id (many to one)",
        "- subscriptions.user_id = users.user_id (one to one)",
    ]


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
    # The join keys go with the question (item 17), only for the tables in
    # it, so the description names no other table's column. The renewal
    # measures are still left out.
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
            assert f"\n- {measure['name']} = {definition}\n" in description
        assert description.endswith(table["rules"])


def test_build_description_puts_measures_between_description_and_rules():
    table = {
        "description": "One row per made-up thing.",
        "measures": [{"name": "things", "definition": "COUNT(thing_id)\n of it."}],
        "rules": "Rules:\n- Only aggregates.\n",
    }
    assert build_description(table) == (
        "One row per made-up thing.\n"
        "Measures (use these definitions):\n"
        "- things = COUNT(thing_id) of it.\n"
        "Rules:\n- Only aggregates.\n"
    )


def test_schema_rules_match_the_guardrail():
    # The guardrail allows WITH and window functions, and blocks a GROUP BY on
    # the raw timestamp, so the prompt names what works instead.
    for dataset in load_datasets(FAKE_CONNECTION).values():
        description = dataset["df"].schema.description
        assert "no WITH" not in description and "no window" not in description
        assert "DATE_TRUNC" in description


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


def test_a_table_outside_v1_is_blocked():
    # A marts or ml table isn't loaded, so a query on it fails the guardrail.
    dataset = load_datasets(FAKE_CONNECTION)["public.trials"]
    with pytest.raises(GuardrailError):
        check_sql(
            "SELECT device_type, AVG(converted) FROM ml.trial_snapshot_latest "
            "GROUP BY device_type",
            dataset["table_names"],
            dataset["id_columns"],
            dataset["time_columns"],
        )
