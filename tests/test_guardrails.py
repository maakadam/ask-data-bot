"""Tests for the Engine guardrails (check_sql). Offline, made-up queries."""

import copy

import pytest

from ask_data_bot.engine.guardrails import (
    GuardrailError,
    check_sql,
    without_comments,
)

PAYMENTS = {"payments", "public.payments"}
USERS = {"users", "public.users"}

# check_sql's arguments after the query, per table.
PAYMENTS_VIEW = (PAYMENTS, {"payment_id", "subscription_id"}, {"payment_date"})
USERS_VIEW = (USERS, {"user_id"}, {"signup_date"})


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT SUM(amount_usd) FROM payments",
        "SELECT SUM(amount_usd), COUNT(DISTINCT subscription_id) "
        "FROM public.payments WHERE payment_date >= DATE '2026-08-01'",
        "SELECT method, SUM(amount_usd) AS revenue FROM payments "
        "GROUP BY method ORDER BY revenue DESC",
        "SELECT COUNT(*) FROM Payments",
        "SELECT COUNT(*) FROM payments WHERE amount_usd > "
        "(SELECT AVG(amount_usd) FROM payments)",
        # WITH, with IDs used freely inside it.
        "WITH paid AS (SELECT subscription_id, SUM(amount_usd) AS total "
        "FROM payments GROUP BY subscription_id) "
        "SELECT COUNT(*), AVG(total) FROM paid",
        # A window function: each payment method's share of revenue (C7).
        "SELECT method, SUM(amount_usd) / SUM(SUM(amount_usd)) OVER () AS share "
        "FROM payments GROUP BY method",
        # IDs in WHERE.
        "SELECT SUM(amount_usd) FROM payments WHERE subscription_id IN "
        "(SELECT subscription_id FROM payments WHERE method = 'paypal')",
        # Any function and any aggregate.
        "SELECT method, STRING_AGG(DISTINCT method, ',') FROM payments GROUP BY 1",
        "SELECT TO_CHAR(payment_date, 'YYYY-MM') AS m, SUM(amount_usd) "
        "FROM payments GROUP BY 1",
        "SELECT MIN(payment_date), MAX(payment_date) FROM payments",
        # The final SELECT reads only parts that aggregate (review finding 1).
        "WITH r AS (SELECT method, SUM(amount_usd) AS rev FROM payments "
        "GROUP BY method) SELECT method, rev / SUM(rev) OVER () AS share FROM r",
        "WITH m AS (SELECT DATE_TRUNC('month', payment_date) AS month, "
        "SUM(amount_usd) AS rev FROM payments GROUP BY 1) "
        "SELECT month, rev - LAG(rev) OVER (ORDER BY month) FROM m",
        "SELECT method, rev FROM (SELECT method, SUM(amount_usd) AS rev "
        "FROM payments GROUP BY method) t",
        # ROLLUP and GROUPING SETS (review finding 2).
        "SELECT method, SUM(amount_usd) FROM payments GROUP BY ROLLUP (method)",
        "SELECT method, SUM(amount_usd) FROM payments GROUP BY GROUPING SETS "
        "((method), ())",
    ],
)
def test_check_sql_allows_aggregate_queries(sql):
    check_sql(sql, *PAYMENTS_VIEW)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT signup_date::date AS day, COUNT(*) FROM users GROUP BY 1",
        "SELECT DATE_TRUNC('month', signup_date) AS m, COUNT(*) FROM users GROUP BY m",
        "SELECT DATE_TRUNC('hour', signup_date), COUNT(*) FROM users "
        "GROUP BY DATE_TRUNC('hour', signup_date)",
        "SELECT EXTRACT(DOW FROM signup_date) AS dow, COUNT(*) FROM users GROUP BY dow",
        # An alias in another case is the same name in Postgres.
        "SELECT country AS Region, COUNT(*) FROM users GROUP BY region",
        # A function in FROM (review finding 6).
        "SELECT d.day, COUNT(u.user_id) FROM generate_series(DATE '2026-07-01', "
        "DATE '2026-07-31', INTERVAL '1 day') AS d(day) LEFT JOIN users u "
        "ON u.signup_date::date = d.day GROUP BY d.day",
    ],
)
def test_check_sql_allows_timestamps_truncated_in_group_by(sql):
    check_sql(sql, *USERS_VIEW)


SUBSCRIPTIONS = {"subscriptions", "public.subscriptions"}
# Three tables Triage named: the union of their names, IDs and timestamps.
REGION_VIEWS = (
    PAYMENTS | SUBSCRIPTIONS | USERS,
    {"payment_id", "subscription_id", "user_id"},
    {"payment_date", "start_date", "end_date", "signup_date"},
    {
        frozenset(("payments.subscription_id", "subscriptions.subscription_id")),
        frozenset(("subscriptions.user_id", "users.user_id")),
    },
)


@pytest.mark.parametrize(
    "sql",
    [
        # Revenue by region: payments, subscriptions and users (item 17).
        "SELECT u.country, SUM(p.amount_usd) AS revenue FROM payments p "
        "JOIN subscriptions s ON s.subscription_id = p.subscription_id "
        "JOIN users u ON u.user_id = s.user_id GROUP BY u.country",
        "SELECT u.country, SUM(p.amount_usd) FROM public.payments p "
        "JOIN public.subscriptions s ON s.subscription_id = p.subscription_id "
        "JOIN public.users u ON u.user_id = s.user_id "
        "WHERE p.payment_date >= DATE '2026-08-01' GROUP BY 1",
        "SELECT u.country, COUNT(DISTINCT s.user_id) FROM subscriptions s "
        "JOIN users u ON u.user_id = s.user_id GROUP BY u.country",
        # The key the other way round, an extra condition, no aliases, USING.
        "SELECT u.country, COUNT(*) FROM subscriptions s JOIN users u "
        "ON s.user_id = u.user_id AND s.plan = 'annual' GROUP BY u.country",
        "SELECT users.country, COUNT(*) FROM subscriptions JOIN users "
        "ON users.user_id = subscriptions.user_id GROUP BY users.country",
        "SELECT plan, SUM(amount_usd) FROM payments JOIN subscriptions "
        "USING (subscription_id) GROUP BY plan",
        # A WITH part joined to a table is free.
        "WITH s AS (SELECT user_id, plan FROM subscriptions) "
        "SELECT u.country, COUNT(*) FROM s JOIN users u ON u.user_id = s.user_id "
        "GROUP BY u.country",
        # Review finding: GROUP BY names the column with or without its table.
        "SELECT u.country, SUM(p.amount_usd) FROM payments p "
        "JOIN subscriptions s ON s.subscription_id = p.subscription_id "
        "JOIN users u ON u.user_id = s.user_id GROUP BY country",
        "SELECT country, SUM(p.amount_usd) FROM payments p "
        "JOIN subscriptions s ON s.subscription_id = p.subscription_id "
        "JOIN users u ON u.user_id = s.user_id GROUP BY u.country",
    ],
)
def test_check_sql_allows_a_join_over_the_named_tables(sql):
    check_sql(sql, *REGION_VIEWS)


@pytest.mark.parametrize(
    "sql",
    [
        # Review finding: a comma or cross join counts every row many times.
        "SELECT u.country, SUM(p.amount_usd) FROM payments p, users u GROUP BY 1",
        "SELECT u.country, SUM(p.amount_usd) FROM payments p CROSS JOIN users u "
        "GROUP BY 1",
        # A join on columns that aren't a key pair.
        "SELECT u.country, SUM(p.amount_usd) FROM payments p "
        "JOIN users u ON u.user_id = p.subscription_id GROUP BY 1",
        "SELECT u.country, COUNT(*) FROM subscriptions s "
        "JOIN users u ON TRUE GROUP BY 1",
        "SELECT u.country, COUNT(*) FROM subscriptions s "
        "JOIN users u ON u.signup_date < s.start_date GROUP BY 1",
        # A key without its table can't be checked.
        "SELECT u.country, COUNT(*) FROM subscriptions s "
        "JOIN users u ON user_id = user_id GROUP BY 1",
        # A table joined to itself.
        "SELECT a.country, COUNT(*) FROM users a JOIN users b "
        "ON a.user_id = b.user_id GROUP BY 1",
        # Inside a WITH part too.
        "WITH t AS (SELECT u.country, p.amount_usd FROM payments p, users u) "
        "SELECT country, SUM(amount_usd) FROM t GROUP BY country",
    ],
)
def test_check_sql_blocks_a_join_off_the_keys(sql):
    with pytest.raises(GuardrailError, match="only on the keys"):
        check_sql(sql, *REGION_VIEWS)


@pytest.mark.parametrize(
    "sql, views, rule",
    [
        # The join error names the keys, or says there are none.
        (
            "SELECT COUNT(*) FROM payments p, users u",
            REGION_VIEWS,
            "payments.subscription_id = ",
        ),
        (
            "SELECT COUNT(*) FROM payments p, users u",
            (PAYMENTS | USERS, set(), set()),
            "none, so never join",
        ),
        (
            "SELECT u.country, COUNT(*) FROM sessions x "
            "JOIN users u ON u.user_id = x.user_id GROUP BY u.country",
            REGION_VIEWS,
            "not sessions",
        ),
        # An ID from a joined table in the output.
        (
            "SELECT s.user_id, SUM(p.amount_usd) FROM payments p "
            "JOIN subscriptions s ON s.subscription_id = p.subscription_id "
            "GROUP BY s.user_id",
            REGION_VIEWS,
            "ID column user_id",
        ),
    ],
)
def test_check_sql_blocks_a_join_with_its_reason(sql, views, rule):
    with pytest.raises(GuardrailError, match=rule):
        check_sql(sql, *views)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT signup_date, COUNT(*) FROM users GROUP BY signup_date",
        "SELECT signup_date AS d, COUNT(*) FROM users GROUP BY 1",
        "SELECT (signup_date) AS d, COUNT(*) FROM users GROUP BY d",
        "SELECT COUNT(*) FROM users GROUP BY signup_date",
        # Postgres reads a plain name in GROUP BY as the table column first.
        "SELECT DATE_TRUNC('month', signup_date) AS signup_date, COUNT(*) "
        "FROM users GROUP BY signup_date",
        "SELECT COUNT(*) FROM users GROUP BY ROLLUP (signup_date)",
    ],
)
def test_check_sql_blocks_group_by_on_a_raw_timestamp(sql):
    with pytest.raises(GuardrailError, match="raw timestamp signup_date"):
        check_sql(sql, *USERS_VIEW)


@pytest.mark.parametrize(
    "sql, rule",
    [
        ("DELETE FROM payments", "SELECT"),
        ("SELECT 1 UNION SELECT 2", "SELECT"),
        ("SELECT COUNT(*) FROM payments; DROP TABLE payments", "one SQL statement"),
        ("SELECT FROM WHERE (", "could not be parsed"),
        ("SELECT COUNT(*) FROM public.users", "Only the tables"),
        (
            "SELECT SUM(p.amount_usd) FROM payments p "
            "JOIN public.subscriptions s ON s.subscription_id = p.subscription_id",
            "Only the tables",
        ),
        (
            "WITH t AS (SELECT * FROM users) SELECT COUNT(*) FROM t",
            "Only the tables",
        ),
        ("SELECT amount_usd, method FROM payments", "Only aggregates"),
        ("SELECT * FROM payments LIMIT 5", "select \\*"),
        ("SELECT p.*, COUNT(*) OVER () FROM payments p", "select \\*"),
        # A window alone gives a value per row, not an aggregate.
        ("SELECT amount_usd * COUNT(*) OVER () FROM payments", "Only aggregates"),
        (
            "SELECT COUNT(*) FILTER (WHERE method = 'card') OVER () FROM payments",
            "Only aggregates",
        ),
        # A WITH part that doesn't aggregate.
        (
            "WITH t AS (SELECT method, amount_usd FROM payments) "
            "SELECT method, amount_usd FROM t",
            "Only aggregates",
        ),
        (
            "SELECT subscription_id, SUM(amount_usd) FROM payments "
            "GROUP BY subscription_id",
            "may only be counted",
        ),
        ("SELECT ARRAY_AGG(payment_id) FROM payments", "may only be counted"),
        (
            "SELECT COUNT(*) FROM payments "
            "WHERE payment_date >= CURRENT_DATE - INTERVAL '30 days'",
            "CURRENT_DATE",
        ),
        (
            "SELECT COUNT(*) FROM payments WHERE payment_date >= NOW() - INTERVAL '1 day'",
            "CURRENT_DATE",
        ),
    ],
)
def test_check_sql_blocks_each_rule(sql, rule):
    with pytest.raises(GuardrailError, match=rule):
        check_sql(sql, *PAYMENTS_VIEW)


@pytest.mark.parametrize(
    "sql, views, tag",
    [
        ("SELECT FROM WHERE (", PAYMENTS_VIEW, "parse"),
        ("SELECT 1; SELECT 2", PAYMENTS_VIEW, "one_statement"),
        ("DELETE FROM payments", PAYMENTS_VIEW, "select_only"),
        ("SELECT COUNT(*) FROM payments WHERE payment_date < NOW()", PAYMENTS_VIEW,
         "current_date"),
        ("SELECT COUNT(*) FROM public.users", PAYMENTS_VIEW, "tables"),
        ("SELECT COUNT(*) FROM payments p, users u", REGION_VIEWS, "join"),
        ("SELECT * FROM payments", PAYMENTS_VIEW, "star"),
        ("SELECT amount_usd FROM payments", PAYMENTS_VIEW, "aggregates"),
        ("SELECT ARRAY_AGG(payment_id) FROM payments", PAYMENTS_VIEW, "ids"),
        ("SELECT COUNT(*) FROM users GROUP BY signup_date", USERS_VIEW,
         "timestamp_group"),
    ],
)
def test_check_sql_names_the_broken_rule_for_the_log(sql, views, tag):
    with pytest.raises(GuardrailError) as raised:
        check_sql(sql, *views)
    assert raised.value.rule == tag


def test_without_comments_keeps_the_query_and_drops_its_comments():
    sql = (
        "-- active paid subscriptions\n"
        "SELECT COUNT(subscription_id) AS n FROM subscriptions\n"
        "WHERE plan IN ('monthly', 'annual') -- paid only\n"
        "  AND (end_date IS NULL OR end_date >= DATE '2026-09-25') /* active */"
    )

    cleaned = without_comments(sql)

    assert "--" not in cleaned and "/*" not in cleaned
    assert "paid only" not in cleaned
    assert " ".join(cleaned.split()) == (
        "SELECT COUNT(subscription_id) AS n FROM subscriptions WHERE plan IN "
        "('monthly', 'annual') AND ( end_date IS NULL OR end_date >= "
        "CAST('2026-09-25' AS DATE) )"
    )


def test_without_comments_leaves_a_query_without_comments_as_it_is():
    # Review finding: rewriting changed DATE_PART into EXTRACT (numeric).
    sql = "SELECT AVG(DATE_PART('day', ends_at - started_at)) AS d FROM trials"
    assert without_comments(sql) == sql


def test_without_comments_keeps_the_functions_of_a_commented_query():
    # Read as PandasAI reads it (no dialect): only the comments go.
    sql = "SELECT AVG(DATE_PART('day', ends_at - started_at)) AS d FROM trials -- x"
    assert "DATE_PART('day'" in without_comments(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT SUM(amount_usd) AS revenue FROM payments;\n-- paid only",
        ";SELECT SUM(amount_usd) AS revenue FROM payments -- all time",
    ],
)
def test_a_stray_semicolon_with_a_comment_passes_and_is_cleaned(sql):
    # Review findings: a comment after the last ";" counted as a second
    # statement; a leading ";" crashed the comment step.
    check_sql(sql, *PAYMENTS_VIEW)
    cleaned = without_comments(sql)
    assert " ".join(cleaned.split()) == (
        "SELECT SUM(amount_usd) AS revenue FROM payments"
    )


def test_guardrail_error_can_be_copied():
    # Review finding: copy and pickle rebuild an error from its message only.
    assert copy.copy(GuardrailError("Some message.")).rule == "other"
