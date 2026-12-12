"""Engine guardrails: every query PandasAI writes is checked before it runs.

The rules: one plain SELECT on the one view Triage picked, using only its own
columns, whose output columns are all aggregates (COUNT, SUM, AVG, MIN, MAX)
or GROUP BY keys, and that only counts ID columns. The read-only database
role is the backstop.
"""

import sqlglot
from sqlglot import exp

# The only aggregates allowed. Others, such as STRING_AGG or ARRAY_AGG, can
# glue single rows together into one cell.
ALLOWED_AGGREGATES = (exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max)

# Today's date in the database is not the analysis date of the data.
CURRENT_TIME_FUNCTIONS = (exp.CurrentDate, exp.CurrentTimestamp, exp.CurrentTime)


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
        if isinstance(key, exp.Column) and key.name == projection.alias:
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


def check_sql(
    sql: str, table_names: set[str], id_columns: set[str], columns: set[str]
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
    if query.find(exp.Anonymous):
        raise GuardrailError(
            "Use only standard SQL functions: aggregates, date and math functions."
        )
    for function in query.find_all(exp.AggFunc):
        if not isinstance(function, ALLOWED_AGGREGATES):
            raise GuardrailError(
                "Use only the aggregates COUNT, SUM, AVG, MIN and MAX."
            )
    if query.find(*CURRENT_TIME_FUNCTIONS):
        raise GuardrailError(
            "Don't use CURRENT_DATE or NOW(): use the analysis date given with "
            "the question."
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
