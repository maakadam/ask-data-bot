"""Tests for the Engine semantic layer: the schema files and load_datasets.

Offline: the datasets are built, but nothing connects to the database.
"""

from ask_data_bot.engine.semantic_layer import load_datasets

PAYMENTS = {"payments", "public.payments"}

# Made-up connection values: nothing connects in these tests.
FAKE_CONNECTION = {
    "host": "db.invalid",
    "port": 5432,
    "user": "reader",
    "password": "not-a-password",
    "database": "beam",
}


def test_load_datasets_builds_one_dataset_per_v1_view():
    datasets = load_datasets(FAKE_CONNECTION)

    assert set(datasets) == {"public.payments", "public.users"}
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
