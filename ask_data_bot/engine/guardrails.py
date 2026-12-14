"""Engine guardrails: every query PandasAI writes is checked before it runs.

A query must be one SELECT on the tables Triage named, joined only on the
keys in their table files. It returns only aggregates, shows ID columns only
counted, doesn't group by a raw timestamp and doesn't read today's date. WITH,
window functions and any other function are allowed.

Simple brakes against the LLM's own mistakes, not hardening against an
attacker (docs/MVP.md, Engine); the read-only database role is the backstop.
"""

import sqlglot
from sqlglot import exp

# Today's date in the database is not the analysis date of the data.
CURRENT_TIME_FUNCTIONS = (exp.CurrentDate, exp.CurrentTimestamp, exp.CurrentTime)


class GuardrailError(Exception):
    """A query broke a guardrail; the message is an instruction for the LLM's retry.

    ``rule`` names the broken rule in one word, for the log.
    """

    def __init__(self, message: str, rule: str = "other"):
        super().__init__(message)
        self.rule = rule


def table_name(table: exp.Table) -> str:
    """Return a table's name with its schema, in lower case."""
    return ".".join(part for part in (table.db, table.name) if part).lower()


def is_group_key(projection: exp.Expression, position: int, keys: list) -> bool:
    """Say whether GROUP BY names this column: by expression, alias or position."""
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
        column = projection.unalias()
        if key == column:
            return True
        # The same column with and without its table: u.country and country.
        if (
            isinstance(key, exp.Column)
            and isinstance(column, exp.Column)
            and key.name.lower() == column.name.lower()
            and (not key.table or not column.table or key.table == column.table)
        ):
            return True
    return False


def has_aggregate(projection: exp.Expression) -> bool:
    """Say whether a selected column holds an aggregate.

    A window-only aggregate (``COUNT(*) OVER ()``) doesn't count: it gives a
    value on every row. One in a subquery does.
    """
    for function in projection.find_all(exp.AggFunc):
        parent = function.parent
        if isinstance(parent, exp.Filter):
            parent = parent.parent
        if not isinstance(parent, exp.Window):
            return True
    return False


def group_keys(select: exp.Select) -> list:
    """Return a SELECT's GROUP BY items, ROLLUP, CUBE and GROUPING SETS included."""
    group = select.args.get("group")
    if not group:
        return []
    keys = list(group.expressions)
    for kind in ("rollup", "cube", "grouping_sets"):
        for node in group.args.get(kind) or []:
            for item in node.expressions:
                keys.extend(item.expressions if isinstance(item, exp.Tuple) else [item])
    return keys


def aggregates_itself(select: exp.Select) -> bool:
    """Say whether a SELECT groups, or selects an aggregate."""
    return bool(select.args.get("group")) or any(
        has_aggregate(projection) for projection in select.expressions
    )


def reads_only_aggregates(select: exp.Select, ctes: dict, seen: tuple = ()) -> bool:
    """Say whether everything a SELECT reads from is already aggregated.

    Each FROM and JOIN part must be a subquery or WITH part that aggregates,
    or in turn reads only such parts. ``seen`` stops a loop of WITH parts.
    """
    sources = [select.args["from"].this] if select.args.get("from") else []
    sources += [join.this for join in select.args.get("joins") or []]
    if not sources:
        return False
    for source in sources:
        name = source.name.lower() if isinstance(source, exp.Table) else ""
        if isinstance(source, exp.Subquery):
            inner = source.this
        elif name in ctes and not source.db and name not in seen:
            inner, seen = ctes[name], seen + (name,)
        else:
            return False
        if not isinstance(inner, exp.Select):
            return False
        if not aggregates_itself(inner) and not reads_only_aggregates(
            inner, ctes, seen
        ):
            return False
    return True


def grouped_expressions(key: exp.Expression, query: exp.Select) -> list:
    """Return what a GROUP BY key groups by: itself, and the column it names.

    The key itself is always included: Postgres reads a plain name as a table
    column before an alias.
    """
    found = [key]
    if isinstance(key, exp.Literal) and not key.is_string and key.this.isdigit():
        position = int(key.this)
        if 1 <= position <= len(query.expressions):
            found.append(query.expressions[position - 1].unalias())
    elif isinstance(key, exp.Column) and not key.table:
        for projection in query.expressions:
            if projection.alias.lower() == key.name.lower():
                found.append(projection.unalias())
    return found


def is_table(source: exp.Expression, ctes: dict) -> bool:
    """Say whether a FROM or JOIN part is a real table (not a WITH part or function)."""
    return (
        isinstance(source, exp.Table)
        and bool(source.name)
        and not (source.name.lower() in ctes and not source.db)
    )


def joined_on_a_key(join: exp.Join, alias: str, tables: dict, join_keys: set) -> bool:
    """Say whether a join links its table to an earlier one on an allowed key.

    ``tables`` maps each name the query uses (this one included) to its bare
    table name; ``join_keys`` holds pairs of ``table.column``.
    """
    joined = tables[alias]
    if join.args.get("on"):
        for equal in join.args["on"].find_all(exp.EQ):
            sides = [equal.left, equal.right]
            if not all(isinstance(side, exp.Column) for side in sides):
                continue
            used = [side.table.lower() for side in sides]
            if alias not in used or not all(name in tables for name in used):
                continue
            pair = frozenset(
                f"{tables[name]}.{side.name.lower()}"
                for name, side in zip(used, sides)
            )
            if pair in join_keys:
                return True
    for column in join.args.get("using") or []:
        name = column.name.lower()
        for other_alias, other in tables.items():
            pair = frozenset((f"{joined}.{name}", f"{other}.{name}"))
            if other_alias != alias and pair in join_keys:
                return True
    return False


def check_joins(query: exp.Select, ctes: dict, join_keys: set) -> None:
    """Check that real tables are joined only on the given keys.

    Two real tables need ``ON`` an allowed key pair, both sides named with
    their table, or ``USING`` one. A join to a WITH part, subquery or function
    is free.

    Raises
    ------
    GuardrailError
        If two real tables are joined another way.
    """
    for select in query.find_all(exp.Select):
        tables = {}
        source = select.args["from"].this if select.args.get("from") else None
        if source is not None and is_table(source, ctes):
            tables[source.alias_or_name.lower()] = source.name.lower()
        for join in select.args.get("joins") or []:
            if not is_table(join.this, ctes):
                continue
            alias = join.this.alias_or_name.lower()
            earlier = bool(tables)
            tables[alias] = join.this.name.lower()
            if earlier and not joined_on_a_key(join, alias, tables, join_keys):
                keys = sorted(" = ".join(sorted(pair)) for pair in join_keys)
                raise GuardrailError(
                    "Join two tables only on the keys given with the question, "
                    "written with their table names or aliases: "
                    f"{'; '.join(keys) or 'none, so never join these tables'}.",
                    "join",
                )


def without_comments(sql: str) -> str:
    """Return a query that passed ``check_sql`` without its SQL comments.

    PandasAI 3.0.0 refuses any query with a comment as malicious: its keyword
    check matches ``--`` and ``/* */``. The LLM often explains its filters in
    comments, and a retry doesn't learn why it was refused. A query without
    either is returned as it is. Otherwise it's read as PandasAI reads it (no
    dialect), so only the comments change, not the functions.
    """
    if "--" not in sql and "/*" not in sql:
        return sql
    statements = [
        statement
        for statement in sqlglot.parse(sql)
        if statement and not isinstance(statement, exp.Semicolon)
    ]
    return statements[0].sql(dialect="postgres", comments=False, pretty=True)


def check_sql(
    sql: str,
    table_names: set[str],
    id_columns: set[str],
    time_columns: set[str],
    join_keys: set = frozenset(),
) -> None:
    """Check a query against the Engine guardrails.

    Parameters
    ----------
    sql : str
        The query PandasAI wants to run.
    table_names : set of str
        The tables Triage named, in lower case (WITH parts are allowed too).
    id_columns : set of str
        ID columns, in lower case: only counted in the output, free in WHERE,
        JOIN and inner queries.
    time_columns : set of str
        Timestamp columns, in lower case: never a raw GROUP BY key.
    join_keys : set of frozenset of str, optional
        Allowed joins, each a pair of ``table.column`` in PandasAI's bare
        names and lower case (``payments.subscription_id``).

    Raises
    ------
    GuardrailError
        If the query breaks a rule.
    """
    try:
        # A comment after the last ";" parses as a statement of its own.
        statements = [
            s
            for s in sqlglot.parse(sql, read="postgres")
            if s and not isinstance(s, exp.Semicolon)
        ]
    except sqlglot.errors.ParseError as error:
        raise GuardrailError("The query could not be parsed.", "parse") from error
    if len(statements) != 1:
        raise GuardrailError("Send exactly one SQL statement.", "one_statement")
    query = statements[0]
    if not isinstance(query, exp.Select):
        raise GuardrailError("Only a single SELECT is allowed.", "select_only")

    if query.find(*CURRENT_TIME_FUNCTIONS):
        raise GuardrailError(
            "Don't use CURRENT_DATE or NOW(): use the analysis date given with "
            "the question.",
            "current_date",
        )

    ctes = {cte.alias.lower(): cte.this for cte in query.find_all(exp.CTE)}
    allowed = table_names | set(ctes)
    for table in query.find_all(exp.Table):
        # A function in FROM, such as generate_series, has no table name.
        if not table.name:
            continue
        name = table_name(table)
        if name not in allowed:
            raise GuardrailError(
                f"Only the tables {', '.join(sorted(table_names))} may be "
                f"queried, not {name}.",
                "tables",
            )
    check_joins(query, ctes, join_keys)

    # The rest is about what the query returns: the outer SELECT. Either it
    # aggregates, and then every column is an aggregate or a GROUP BY key, or
    # it reads only WITH parts or subqueries that aggregate.
    keys = group_keys(query)
    check_columns = aggregates_itself(query) or not reads_only_aggregates(
        query, ctes
    )
    for position, projection in enumerate(query.expressions, start=1):
        for star in projection.find_all(exp.Star):
            if not star.find_ancestor(exp.Count):
                raise GuardrailError(
                    "Don't select *: name the columns to aggregate.", "star"
                )
        if (
            check_columns
            and not has_aggregate(projection)
            and not is_group_key(projection, position, keys)
        ):
            raise GuardrailError(
                "Only aggregates may be returned: every selected column must be "
                "an aggregate or a GROUP BY key, or come from a WITH part or "
                "subquery that aggregates.",
                "aggregates",
            )
        for column in projection.find_all(exp.Column):
            if column.name.lower() in id_columns and not column.find_ancestor(
                exp.Count
            ):
                raise GuardrailError(
                    f"The ID column {column.name} may only be counted in the "
                    f"output, for example COUNT(DISTINCT {column.name}).",
                    "ids",
                )

    for key in keys:
        for grouped in grouped_expressions(key, query):
            while isinstance(grouped, exp.Paren):
                grouped = grouped.this
            if isinstance(grouped, exp.Column) and grouped.name.lower() in time_columns:
                raise GuardrailError(
                    f"Don't group by the raw timestamp {grouped.name}: group by "
                    f"DATE_TRUNC('day', {grouped.name}), {grouped.name}::date or "
                    "the like, and repeat that expression in GROUP BY.",
                    "timestamp_group",
                )
