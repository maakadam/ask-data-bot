"""Engine guardrails: every query PandasAI writes is checked before it runs.

The rules: one plain SELECT on the one view Triage picked, using only its own
columns, whose output columns are all aggregates (COUNT, SUM, AVG, MIN, MAX)
or GROUP BY keys, that only counts ID columns, and that groups timestamps by
day or coarser. The read-only database role is the backstop.
"""

import re

import sqlglot
from sqlglot import exp

# The only aggregates allowed. Others, such as STRING_AGG or ARRAY_AGG, can
# glue single rows together into one cell.
ALLOWED_AGGREGATES = (exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max)

# Today's date in the database is not the analysis date of the data. Postgres
# also reads these strings as dates relative to today ('today'::date).
CURRENT_TIME_FUNCTIONS = (exp.CurrentDate, exp.CurrentTimestamp, exp.CurrentTime)
CURRENT_TIME_WORDS = {"now", "today", "tomorrow", "yesterday"}

# A timestamp may be selected or grouped by day or coarser. Finer than that
# (the exact time, a SECOND or EPOCH), each group can be a single row.
# DOW, ISODOW and DOY are the day of the week or year.
COARSE_TIME_UNITS = {"DAY", "WEEK", "MONTH", "QUARTER", "YEAR", "ISOYEAR"}
COARSE_TIME_UNITS |= {"DOW", "ISODOW", "DOY"}


class GuardrailError(Exception):
    """A query broke an Engine guardrail. The message says which rule.

    PandasAI shows the message to the LLM when it retries, so it is written
    as an instruction.
    """


def table_name(table: exp.Table) -> str:
    """Return a table's name with its schema, in lower case."""
    return ".".join(part for part in (table.db, table.name) if part).lower()


def is_group_key(projection: exp.Expression, position: int, keys: list) -> bool:
    """Say whether GROUP BY names this column: by expression, alias or position.

    Parameters
    ----------
    projection : sqlglot.exp.Expression
        One column of the SELECT list, with its alias if it has one.
    position : int
        Its position in the SELECT list, counted from 1.
    keys : list of sqlglot.exp.Expression
        The GROUP BY items.
    """
    for key in keys:
        if (
            isinstance(key, exp.Literal)
            and not key.is_string
            and key.this == str(position)
        ):
            return True
        # Postgres folds unquoted names to lower case: AS Region is region.
        alias = projection.alias.lower()
        if isinstance(key, exp.Column) and alias and key.name.lower() == alias:
            return True
        if key == projection.unalias():
            return True
    return False


def has_own_aggregate(projection: exp.Expression, query: exp.Select) -> bool:
    """Say whether a selected column holds an aggregate of the query itself.

    An aggregate inside a subquery doesn't count: glued to a row-level value
    (``country || (SELECT MIN('') FROM users)``) it would let single rows out.
    """
    return any(
        function.find_ancestor(exp.Select) is query
        for function in projection.find_all(exp.AggFunc)
    )


def is_coarse_time(column: exp.Column) -> bool:
    """Say whether a timestamp column is used by day or coarser.

    Either the column is the direct argument (brackets aside) of a cast to
    date, or of ``DATE_TRUNC`` or ``EXTRACT`` with a unit of a day or more;
    or it sits inside an aggregate (``MIN``, ``MAX``) of the same SELECT.
    Arithmetic in between doesn't count: it can turn seconds into days, as in
    ``DATE_TRUNC('day', DATE '2000-01-01' + (signup_date - ...) * 86400)``.
    """
    parent = column.parent
    while isinstance(parent, exp.Paren):
        parent = parent.parent
    if isinstance(parent, exp.Cast) and parent.to.is_type("date"):
        return True
    if isinstance(parent, (exp.TimestampTrunc, exp.DateTrunc)):
        return parent.text("unit").upper() in COARSE_TIME_UNITS
    if isinstance(parent, exp.Extract):
        return parent.this.name.upper() in COARSE_TIME_UNITS
    node = parent
    while node is not None and not isinstance(node, exp.Select):
        if isinstance(node, exp.AggFunc):
            return True
        node = node.parent
    return False


def check_sql(
    sql: str,
    table_names: set[str],
    id_columns: set[str],
    columns: set[str],
    time_columns: set[str],
) -> None:
    """Check a query against the Engine guardrails.

    Parameters
    ----------
    sql : str
        The query PandasAI wants to run.
    table_names : set of str
        The names the query may use for the view, in lower case.
    id_columns : set of str
        The ID columns, which the query may only use inside ``COUNT``.
    columns : set of str
        The view's columns, in lower case. Any other name (except an alias
        the query defines) is blocked. A table's name or alias used as a
        column (a whole row, ``u::text``) is always blocked.
    time_columns : set of str
        The view's timestamp columns, in lower case. In the selected columns
        and GROUP BY they may only be used by day or coarser.

    Raises
    ------
    GuardrailError
        If the query breaks a rule.
    """
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s]
    except sqlglot.errors.ParseError as error:
        raise GuardrailError("The query could not be parsed.") from error
    if len(statements) != 1:
        raise GuardrailError("Send exactly one SQL statement.")
    query = statements[0]
    if not isinstance(query, exp.Select):
        raise GuardrailError("Only a single SELECT is allowed.")
    if query.find(exp.With, exp.Window):
        raise GuardrailError("Don't use WITH or window functions (OVER).")
    # Their keys are not in the GROUP BY list the checks below read.
    if query.find(exp.GroupingSets, exp.Rollup, exp.Cube):
        raise GuardrailError(
            "Use a plain GROUP BY, without GROUPING SETS, ROLLUP or CUBE."
        )
    # FROM payments AS p(amount_usd) would rename payment_id to amount_usd.
    if any(alias.args.get("columns") for alias in query.find_all(exp.TableAlias)):
        raise GuardrailError("Don't rename columns in a table alias.")
    if query.find(exp.Anonymous):
        raise GuardrailError(
            "Use only standard SQL functions: aggregates, date and math functions."
        )
    for function in query.find_all(exp.AggFunc):
        if not isinstance(function, ALLOWED_AGGREGATES):
            raise GuardrailError(
                "Use only the aggregates COUNT, SUM, AVG, MIN and MAX."
            )
    # Each word of each string: Postgres also reads 'yesterday 00:00'.
    words = set()
    for literal in query.find_all(exp.Literal):
        if literal.is_string:
            words |= set(re.findall(r"[a-z]+", literal.this.lower()))
    if query.find(*CURRENT_TIME_FUNCTIONS) or words & CURRENT_TIME_WORDS:
        raise GuardrailError(
            "Don't use CURRENT_DATE, NOW() or 'today': use the analysis date "
            "given with the question."
        )

    for table in query.find_all(exp.Table):
        name = table_name(table)
        if name not in table_names:
            raise GuardrailError(
                f"Only the table {min(table_names, key=len)} may be queried, "
                f"not {name}."
            )

    keys = query.args["group"].expressions if query.args.get("group") else []
    for position, projection in enumerate(query.expressions, start=1):
        if has_own_aggregate(projection, query) or is_group_key(
            projection, position, keys
        ):
            continue
        raise GuardrailError(
            "Only aggregates may be returned: every selected column must be an "
            "aggregate (COUNT, SUM, AVG, MIN, MAX) or a GROUP BY key."
        )

    for star in query.find_all(exp.Star):
        if not star.find_ancestor(exp.Count):
            raise GuardrailError("Don't select *: name the columns to aggregate.")
    # A table's name or alias used as a column is the whole row (``p::text``),
    # IDs and all. Checked first, so a select alias can't hide it.
    row_names = set()
    for table in query.find_all(exp.Table, exp.Subquery):
        row_names |= {table.name.lower(), table.alias.lower()} - {""}
    known = columns | {alias.alias.lower() for alias in query.find_all(exp.Alias)}
    for column in query.find_all(exp.Column):
        if column.name.lower() in row_names:
            raise GuardrailError(
                f"{column.name} is a table, not a column: name the columns to "
                "aggregate."
            )
        if column.name.lower() not in known:
            raise GuardrailError(
                f"Unknown column {column.name}: use only the columns of the "
                f"table {min(table_names, key=len)}."
            )
    for column in query.find_all(exp.Column):
        if column.name.lower() in id_columns and not column.find_ancestor(exp.Count):
            raise GuardrailError(
                f"The ID column {column.name} may only be counted, for example "
                f"COUNT(DISTINCT {column.name})."
            )

    # Every SELECT, subqueries included: an inner one could pass exact times up.
    for select in query.find_all(exp.Select):
        group = select.args.get("group")
        for part in select.expressions + (group.expressions if group else []):
            for column in part.find_all(exp.Column):
                if column.name.lower() in time_columns and not is_coarse_time(column):
                    raise GuardrailError(
                        f"Use {column.name} by day or coarser: DATE_TRUNC('day', "
                        f"{column.name}), {column.name}::date, EXTRACT(MONTH FROM "
                        f"{column.name}), MIN or MAX. Filter on it in WHERE as needed."
                    )
