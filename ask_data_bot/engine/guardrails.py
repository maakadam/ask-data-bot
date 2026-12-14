"""Engine guardrails: every query PandasAI writes is checked before it runs.

Simple brakes against the LLM's own mistakes (docs/MVP.md, Engine), not
hardening against an attacker. A query must be one SELECT on the tables
Triage named, joined only on the keys in their table files; it returns only aggregates, shows ID columns only counted,
doesn't group by a raw timestamp and doesn't read today's date. Everything
else is allowed: WITH, window functions, any aggregate or function. The
read-only database role is the backstop.
"""

import sqlglot
from sqlglot import exp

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

    An aggregate that is only the function of a window doesn't count, with
    or without FILTER: ``COUNT(*) OVER ()`` gives a value on every row. After
    a GROUP BY, ``SUM(SUM(amount_usd)) OVER ()`` still counts, through the
    inner SUM. An aggregate in a subquery counts too, as docs/MVP.md drops
    that rule: ``(SELECT SUM(amount_usd) FROM payments)`` is a column.
    """
    for function in projection.find_all(exp.AggFunc):
        parent = function.parent
        if isinstance(parent, exp.Filter):
            parent = parent.parent
        if not isinstance(parent, exp.Window):
            return True
    return False


def group_keys(select: exp.Select) -> list:
    """Return a SELECT's GROUP BY items, also those in ROLLUP, CUBE and GROUPING SETS."""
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

    True when each part in its FROM and JOINs is a subquery or one of the
    query's WITH parts that aggregates itself, or in turn reads only such
    parts. A real table, or a function such as ``generate_series``, is not.

    Parameters
    ----------
    select : sqlglot.exp.Select
        The SELECT to look at.
    ctes : dict of str to sqlglot.exp.Expression
        The query's WITH parts, by name in lower case.
    seen : tuple of str
        The WITH parts already followed, so a loop ends.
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

    A key may name a selected column by position (``GROUP BY 1``) or by
    alias. Postgres reads a plain name as a table column first, so the key
    itself is always returned too.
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
    """Say whether a FROM or JOIN part is a real table, not a WITH part or a function."""
    return (
        isinstance(source, exp.Table)
        and bool(source.name)
        and not (source.name.lower() in ctes and not source.db)
    )


def joined_on_a_key(join: exp.Join, alias: str, tables: dict, join_keys: set) -> bool:
    """Say whether a join links its table to an earlier table on a given key.

    Parameters
    ----------
    join : sqlglot.exp.Join
        The join, whose own part is a real table.
    alias : str
        The name the query uses for that table, in lower case.
    tables : dict of str to str
        The real tables of the SELECT so far, this one included: the name the
        query uses for each, in lower case, to its bare table name.
    join_keys : set of frozenset of str
        The allowed joins, each a pair of ``table.column``.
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

    A join between two real tables needs an ``ON`` with one of the allowed
    key pairs, both columns named with their table (``p.subscription_id =
    s.subscription_id``), or ``USING`` on one. So a cross join, a comma join
    or a join on other columns is blocked. A join to a WITH part, a subquery
    or a function such as ``generate_series`` is free.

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
                    f"{'; '.join(keys) or 'none, so never join these tables'}."
                )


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
        The names the query may use for the tables Triage named, in lower
        case. Names of the query's own WITH parts are allowed too.
    id_columns : set of str
        The ID columns, in lower case. In the output they may only be
        counted; in WHERE, JOIN and inner queries they may be used freely.
    time_columns : set of str
        The timestamp columns, in lower case. GROUP BY may not use one raw.
    join_keys : set of frozenset of str, optional
        The joins allowed between the tables, each a pair of
        ``table.column`` in PandasAI's bare names and lower case. Two real
        tables may be joined only on one of them.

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

    if query.find(*CURRENT_TIME_FUNCTIONS):
        raise GuardrailError(
            "Don't use CURRENT_DATE or NOW(): use the analysis date given with "
            "the question."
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
                f"queried, not {name}."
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
                raise GuardrailError("Don't select *: name the columns to aggregate.")
        if (
            check_columns
            and not has_aggregate(projection)
            and not is_group_key(projection, position, keys)
        ):
            raise GuardrailError(
                "Only aggregates may be returned: every selected column must be "
                "an aggregate or a GROUP BY key, or come from a WITH part or "
                "subquery that aggregates."
            )
        for column in projection.find_all(exp.Column):
            if column.name.lower() in id_columns and not column.find_ancestor(
                exp.Count
            ):
                raise GuardrailError(
                    f"The ID column {column.name} may only be counted in the "
                    f"output, for example COUNT(DISTINCT {column.name})."
                )

    for key in keys:
        for grouped in grouped_expressions(key, query):
            while isinstance(grouped, exp.Paren):
                grouped = grouped.this
            if isinstance(grouped, exp.Column) and grouped.name.lower() in time_columns:
                raise GuardrailError(
                    f"Don't group by the raw timestamp {grouped.name}: group by "
                    f"DATE_TRUNC('day', {grouped.name}), {grouped.name}::date or "
                    "the like, and repeat that expression in GROUP BY."
                )
