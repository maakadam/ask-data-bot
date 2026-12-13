"""Tests for the checks on PandasAI's generated code and its answer.

Offline. Nothing here is run: the code is only read. The secrets are made up.
"""

import pytest

from ask_data_bot.engine.code_check import check_code, contains_secret
from ask_data_bot.engine.guardrails import GuardrailError

# What PandasAI usually writes: a query, then a little pandas.
TYPICAL_CODE = '''
import pandas as pd
import numpy as np
from datetime import datetime, timedelta

sql_query = """
SELECT method, SUM(amount_usd) AS revenue_usd FROM payments GROUP BY method
"""
df = execute_sql_query(sql_query)
df = df.sort_values("revenue_usd", ascending=False).reset_index(drop=True)
df["month"] = pd.to_datetime("2026-08-01")
total = float(np.round(df["revenue_usd"].sum(), 2))
text = df.to_string(index=False)
result = {"type": "dataframe", "value": df}
'''


def test_check_code_allows_typical_pandas_code():
    check_code(TYPICAL_CODE)


def test_check_code_allows_a_variable_named_query_and_f_strings():
    check_code('query = "SELECT COUNT(*) FROM users"\nx = f"{query} {1:,}"')


def test_check_code_allows_print():
    check_code("print(df)")


def test_check_code_allows_ordinary_variable_names():
    # Re-review R9: the _ and file prefix rules are for attributes and imports.
    check_code("for _ in range(3):\n    pass\n_tmp = 1\nloaded = 2\nto_plot = df")


@pytest.mark.parametrize(
    "code, rule",
    [
        ("x = __builtins__", "use __builtins__"),
        ("x = df._mgr", "use _mgr"),
        ("from pandas import read_csv", "use read_csv"),
        ("import pandas as _pd", "use _pd"),
    ],
)
def test_check_code_still_blocks_attributes_and_imports(code, rule):
    with pytest.raises(GuardrailError, match=rule):
        check_code(code)


@pytest.mark.parametrize(
    "code, rule",
    [
        # Imports other than pandas, numpy, datetime and math.
        ("import os", "import os"),
        ("import psycopg2", "import psycopg2"),
        ("import numpy.ctypeslib", "import numpy.ctypeslib"),
        ("from pandas.io.common import os", "use os"),
        ("from pandas.io.common import stringify_path", "import pandas.io.common"),
        ("from datetime import datetime as os", "use os"),
        # Secrets through a module chain or a builtin.
        ("x = pd.io.common.os.environ['DB_PASS']", "use environ"),
        ("x = pd.io.common.os", "use os"),
        ("x = open('.env').read()", "use open"),
        ("x = getattr(pd, 'io')", "use getattr"),
        ("x = __import__('os')", "use __import__"),
        ("x = execute_sql_query.__self__", "use __self__"),
        ("x = '{0.__class__}'", "__"),
        # A class pattern reads attributes by name (re-review R1).
        ("match pd:\n    case object(io=x):\n        pass", "match statements"),
        # Strings built at run time, read as attribute names or code (R2).
        ("x = ('{0.' + '_' * 2 + 'class' + '_' * 2 + '}').format(1)", "use .format"),
        ("x = '{0}'.format_map(d)", "use .format_map"),
        ("df = df.query('@pd.io.common')", "use .query"),
        ("df = df.eval('a + b')", "use .eval"),
        ("x = chr(95) * 2", "use chr"),
        # Files and other connections.
        ("df = pd.read_csv('.env')", "use read_csv"),
        ("df = pd.read_sql('SELECT 1', 'postgresql://')", "use read_sql"),
        ("x = np.loadtxt('.env')", "use loadtxt"),
        ("df.to_csv('ask_data_bot/main.py')", "use to_csv"),
        ("plt.savefig('x.png')", "use savefig"),
        # More file readers and writers (R6).
        ("x = np.fromregex('.env', 'x', [('a', 'S9')])", "use fromregex"),
        ("x = np.lib.format.open_memmap('.env')", "use open_memmap"),
        ("x = np.lib", "use lib"),
        ("x = plt.gcf().canvas", "use canvas"),
        ("fig.print_png('x.png')", "use print_png"),
        ("x = (", "could not be parsed"),
    ],
)
def test_check_code_blocks_unsafe_code(code, rule):
    with pytest.raises(GuardrailError, match=rule):
        check_code(code)


def test_contains_secret(monkeypatch):
    monkeypatch.setenv("DB_PASS", "made-up-db-password")
    monkeypatch.setenv("DB_USER", "short")

    assert contains_secret("The value is made-up-db-password.")
    # Under 8 characters: too likely to match an ordinary word.
    assert not contains_secret("a short answer")
    assert not contains_secret("97,036")
