"""Tests for the Engine semantic layer: the schema files and load_datasets.

Offline: the datasets are built, but nothing connects to the database.
"""

from ask_data_bot.engine.guardrails import check_sql
from ask_data_bot.engine.semantic_layer import load_datasets
from ask_data_bot.triage.index import load_index

PAYMENTS = {"payments", "public.payments"}

# Made-up connection values: nothing connects in these tests.
FAKE_CONNECTION = {
    "host": "db.invalid",
    "port": 5432,
    "user": "reader",
    "password": "not-a-password",
    "database": "beam",
}


def test_load_datasets_builds_one_dataset_per_index_table():
    # Item 16: every index table loads, the excluded one never.
    datasets = load_datasets(FAKE_CONNECTION)

    assert set(datasets) == {table["table"] for table in load_index()}
    assert len(datasets) == 8
    payments = datasets["public.payments"]
    assert payments["table_names"] == PAYMENTS
    assert payments["id_columns"] == {"payment_id", "subscription_id"}
    assert datasets["public.users"]["id_columns"] == {"user_id"}
    assert payments["time_columns"] == {"payment_date"}
    assert datasets["public.users"]["time_columns"] == {"signup_date"}


def test_schema_has_columns_measures_and_no_joins():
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
    # Nothing v1 can't run: no joins, no renewal measures (they need another table).
    assert "JOIN" not in schema.description
    assert "renewal" not in schema.description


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


def test_snapshots_read_their_latest_views():
    datasets = load_datasets(FAKE_CONNECTION)
    for view in ("ml.churn_snapshot", "ml.trial_snapshot"):
        dataset = datasets[view]
        latest = view.split(".")[1] + "_latest"
        # Bare name: the search_path set in main.py finds it in ml.
        assert dataset["df"].schema.source.table == latest
        assert dataset["table_names"] == {latest, view, f"ml.{latest}"}


def test_every_schema_names_its_ids_and_sets_no_schema_in_the_source():
    for view, dataset in load_datasets(FAKE_CONNECTION).items():
        schema = dataset["df"].schema
        assert "." not in schema.source.table, view
        # Every table but the daily marts table has user or event IDs.
        if view != "marts.user_activity_metrics":
            assert dataset["id_columns"], view


def test_latest_names_pass_the_guardrail():
    datasets = load_datasets(FAKE_CONNECTION)
    dataset = datasets["ml.trial_snapshot"]
    for name in ("trial_snapshot_latest", "ml.trial_snapshot_latest"):
        check_sql(
            f"SELECT device_type, AVG(converted) FROM {name} GROUP BY device_type",
            dataset["table_names"],
            dataset["id_columns"],
            dataset["time_columns"],
        )
