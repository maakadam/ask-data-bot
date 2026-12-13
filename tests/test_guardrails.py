"""Tests for the Engine guardrails (check_sql). Offline, made-up queries."""

import pytest

from ask_data_bot.engine.guardrails import GuardrailError, check_sql

PAYMENTS = {"payments", "public.payments"}
PAYMENT_IDS = {"payment_id", "subscription_id"}
PAYMENT_COLUMNS = PAYMENT_IDS | {"payment_date", "amount_usd", "method"}
USERS = {"users", "public.users"}
USER_IDS = {"user_id"}
USER_COLUMNS = USER_IDS | {"signup_date", "country", "device_type"}

# check_sql's arguments after the query, per view.
PAYMENTS_VIEW = (PAYMENTS, PAYMENT_IDS, PAYMENT_COLUMNS, {"payment_date"})
USERS_VIEW = (USERS, USER_IDS, USER_COLUMNS, {"signup_date"})


@pytest.mark.parametrize(
    "sql, view",
    [
        ("SELECT SUM(amount_usd) FROM payments", PAYMENTS_VIEW),
        (
            "SELECT SUM(amount_usd), COUNT(DISTINCT subscription_id) "
            "FROM public.payments WHERE payment_date >= DATE '2026-08-01'",
            PAYMENTS_VIEW,
        ),
        (
            "SELECT device_type, COUNT(DISTINCT user_id) AS signups FROM users "
            "GROUP BY device_type ORDER BY device_type",
            USERS_VIEW,
        ),
        (
            "SELECT DATE_TRUNC('month', payment_date)::date AS payment_month, "
            "method, SUM(amount_usd) FROM payments GROUP BY 1, 2 ORDER BY 1, 2",
            PAYMENTS_VIEW,
        ),
        (
            "SELECT country AS region, COUNT(*) FILTER (WHERE device_type = 'iOS') "
            "FROM users GROUP BY region",
            USERS_VIEW,
        ),
        (
            "SELECT COUNT(*) FROM payments WHERE amount_usd > "
            "(SELECT AVG(amount_usd) FROM payments)",
            PAYMENTS_VIEW,
        ),
        ("SELECT COUNT(*) FROM Payments", PAYMENTS_VIEW),
        # Strings with ordinary words (only date words like 'today' are blocked).
        (
            "SELECT SUM(amount_usd) FROM payments WHERE method = 'card' "
            "AND payment_date >= DATE '2026-09-24' - INTERVAL '30 days'",
            PAYMENTS_VIEW,
        ),
        (
            "SELECT MIN(p.payment_date), MAX(p.amount_usd) FROM payments p "
            "WHERE p.payment_date < DATE '2026-09-01'",
            PAYMENTS_VIEW,
        ),
        (
            "SELECT EXTRACT(MONTH FROM signup_date) AS m, COUNT(*) FROM users "
            "WHERE signup_date >= DATE '2026-09-24' - INTERVAL '30 days' GROUP BY m",
            USERS_VIEW,
        ),
    ],
)
def test_check_sql_allows_aggregates_on_the_view(sql, view):
    check_sql(sql, *view)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT signup_date::date AS day, COUNT(*) FROM users GROUP BY 1",
        "SELECT DATE_TRUNC('week', signup_date) AS week, COUNT(*) FROM users GROUP BY 1",
        "SELECT EXTRACT(DOW FROM signup_date) AS dow, COUNT(*) FROM users GROUP BY dow",
        "SELECT country, MIN(signup_date), MAX(signup_date) FROM users GROUP BY country",
        "SELECT (signup_date)::date AS day, COUNT(*) FROM users GROUP BY 1",
        "SELECT MAX(signup_date + INTERVAL '1 day') FROM users",
        # An alias in another case is the same name in Postgres (review F9).
        "SELECT country AS Region, COUNT(*) FROM users GROUP BY region",
    ],
)
def test_check_sql_allows_timestamps_by_day_or_coarser(sql):
    check_sql(sql, *USERS_VIEW)


@pytest.mark.parametrize(
    "sql",
    [
        # One group per user account (review F4).
        "SELECT signup_date, country, device_type, COUNT(*) FROM users "
        "GROUP BY 1, 2, 3 ORDER BY 1 DESC LIMIT 50",
        "SELECT signup_date::text AS t, COUNT(*) FROM users GROUP BY t",
        "SELECT DATE_TRUNC('second', signup_date) AS s, COUNT(*) FROM users GROUP BY s",
        "SELECT EXTRACT(EPOCH FROM signup_date) AS e, COUNT(*) FROM users GROUP BY e",
        "SELECT d, COUNT(*) FROM (SELECT signup_date AS d FROM users) t GROUP BY d",
        # Arithmetic inside the wrapper turns seconds into days (re-review R5).
        "SELECT DATE_TRUNC('day', TIMESTAMP '2000-01-01' + (signup_date - "
        "TIMESTAMP '2000-01-01') * 86400) AS d, COUNT(*) FROM users GROUP BY d",
        "SELECT EXTRACT(DAY FROM (signup_date - TIMESTAMP '2000-01-01') * 86400) "
        "AS d, COUNT(*) FROM users GROUP BY d",
        # Kept blocked; the schema Rules name what works instead (re-review R8).
        "SELECT TO_CHAR(signup_date, 'YYYY-MM') AS m, COUNT(*) FROM users GROUP BY 1",
        "SELECT DATE(signup_date) AS d, COUNT(*) FROM users GROUP BY 1",
    ],
)
def test_check_sql_blocks_exact_timestamps(sql):
    with pytest.raises(GuardrailError, match="by day or coarser"):
        check_sql(sql, *USERS_VIEW)


@pytest.mark.parametrize(
    "group_by",
    [
        "ROLLUP(signup_date)",
        "CUBE(signup_date)",
        "GROUPING SETS ((signup_date))",
    ],
)
def test_check_sql_blocks_grouping_sets(group_by):
    # One group per exact timestamp, hidden from the GROUP BY list (re-review R4).
    sql = (
        "SELECT MIN(signup_date), MIN(country), MIN(device_type) FROM users "
        f"GROUP BY {group_by}"
    )
    with pytest.raises(GuardrailError, match="plain GROUP BY"):
        check_sql(sql, *USERS_VIEW)


@pytest.mark.parametrize(
    "sql, rule",
    [
        ("DELETE FROM payments", "SELECT"),
        ("UPDATE payments SET amount_usd = 0", "SELECT"),
        ("SELECT COUNT(*) FROM payments; DROP TABLE payments", "one SQL statement"),
        ("SELECT COUNT(*) FROM public.users", "Only the table"),
        (
            "SELECT SUM(p.amount_usd) FROM payments p "
            "JOIN public.subscriptions s ON s.subscription_id = p.subscription_id",
            "Only the table",
        ),
        (
            "SELECT COUNT(*) FROM subscriptions, (WITH subscriptions AS "
            "(SELECT 1 AS x) SELECT x FROM subscriptions) t",
            "WITH",
        ),
        (
            "SELECT COUNT(*), query_to_xml('select * from subscriptions', true, "
            "false, '') FROM payments",
            "standard SQL functions",
        ),
        ("SELECT amount_usd, method FROM payments", "Only aggregates"),
        ("SELECT * FROM payments LIMIT 5", "Only aggregates"),
        (
            "SELECT * FROM payments WHERE amount_usd > "
            "(SELECT AVG(amount_usd) FROM payments) LIMIT 5",
            "Only aggregates",
        ),
        ("SELECT p.*, COUNT(*) OVER () FROM payments p", "WITH or window"),
        ("SELECT COUNT(*) FROM (SELECT * FROM payments) t", "select \\*"),
        (
            "SELECT payment_id, SUM(amount_usd) FROM payments GROUP BY payment_id",
            "may only be counted",
        ),
        (
            "SELECT subscription_id, SUM(amount_usd) FROM payments "
            "GROUP BY subscription_id LIMIT 20",
            "may only be counted",
        ),
        ("SELECT ARRAY_AGG(payment_id) FROM payments", "COUNT, SUM, AVG"),
        ("SELECT FROM WHERE (", "could not be parsed"),
        # Aggregates that glue single rows into one cell.
        (
            "SELECT STRING_AGG(method || amount_usd::text, ',') FROM payments",
            "COUNT, SUM, AVG",
        ),
        ("SELECT ARRAY_AGG(method) FROM payments", "COUNT, SUM, AVG"),
        # A table alias used as a whole row, IDs and all.
        ("SELECT STRING_AGG(p::text, ',') FROM payments p", "COUNT, SUM, AVG"),
        (
            "SELECT payment_date, MIN(p::text) FROM payments p GROUP BY payment_date",
            "p is a table",
        ),
        # The same, with a select alias named like the table alias (review F1).
        (
            "SELECT DATE_TRUNC('day', payment_date) AS d, COUNT(*) AS p, "
            "MIN(p::text) FROM payments p GROUP BY d LIMIT 50",
            "p is a table",
        ),
        # Also a whole row (p), but the aggregate rule (review F2) stops it first.
        (
            "SELECT p::text || (SELECT MIN('') FROM payments) AS p "
            "FROM payments p LIMIT 50",
            "Only aggregates",
        ),
        ("SELECT MIN(payments::text) FROM payments", "payments is a table"),
        ("SELECT MIN(t::text) FROM (SELECT method FROM payments) t", "t is a table"),
        ("SELECT SUM(amount) FROM payments", "Unknown column amount"),
        # A column list on a table alias renames an ID column (re-review R3).
        (
            "SELECT method, SUM(amount_usd) FROM payments AS p(method, amount_usd) "
            "GROUP BY method",
            "rename columns",
        ),
        # A row-level column glued to a subquery's aggregate (review F2).
        (
            "SELECT method || ' ' || amount_usd::text || "
            "(SELECT MIN('') FROM payments) AS r FROM payments LIMIT 50",
            "Only aggregates",
        ),
        # Today in the database is not the analysis date.
        (
            "SELECT COUNT(*) FROM payments "
            "WHERE payment_date >= CURRENT_DATE - INTERVAL '30 days'",
            "CURRENT_DATE",
        ),
        (
            "SELECT COUNT(*) FROM payments WHERE payment_date >= NOW() - INTERVAL '1 day'",
            "CURRENT_DATE",
        ),
        # Postgres' date words (review F7).
        (
            "SELECT COUNT(*) FROM payments "
            "WHERE payment_date >= 'today'::date - INTERVAL '30 days'",
            "CURRENT_DATE",
        ),
        ("SELECT COUNT(*) FROM payments WHERE payment_date < ' Now '", "CURRENT_DATE"),
        # A date word inside a longer string (re-review R10).
        (
            "SELECT COUNT(*) FROM payments "
            "WHERE payment_date >= 'yesterday 00:00'::timestamp",
            "CURRENT_DATE",
        ),
        ("SELECT COUNT(*) FROM payments WHERE payment_date < 'now()'", "CURRENT_DATE"),
    ],
)
def test_check_sql_blocks_unsafe_queries(sql, rule):
    with pytest.raises(GuardrailError, match=rule):
        check_sql(sql, *PAYMENTS_VIEW)
