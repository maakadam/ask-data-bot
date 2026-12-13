"""Checks on the Python PandasAI writes: before it runs, and on its answer.

PandasAI 3.0.0 runs the generated code with plain ``exec``, with all of
Python's builtins and ``pd``, ``np`` and ``plt``. A question can steer that
code, so before it runs, ``check_code`` reads it (Python's ``ast``) and blocks
what could reach secrets, files, the network or another database connection.
Before an answer is posted, ``contains_secret`` looks for the bot's own
secrets in it.

This is a blocklist, not a sandbox: it raises the bar, it doesn't make the
code safe. A sandbox is planned after v1 (see docs/DECISIONS.md).
"""

import ast
import os

from ask_data_bot.engine.guardrails import GuardrailError

# The only modules the code may import. Exact names: not numpy.ctypeslib.
ALLOWED_IMPORTS = {"pandas", "numpy", "datetime", "math"}

# Names and attributes the code may not use. Builtins that run, read or reach
# anything by name; module names that lead to the operating system (as in
# pd.io.common.os.environ); and what reads or writes files or connections.
BLOCKED_NAMES = {
    # Builtins
    "eval", "exec", "compile", "open", "input", "breakpoint", "help", "exit",
    "quit", "getattr", "setattr", "delattr", "globals", "locals", "vars", "dir",
    "chr",
    # Modules reachable as attributes
    "os", "sys", "io", "subprocess", "shutil", "socket", "pathlib", "builtins",
    "importlib", "ctypes", "ctypeslib", "f2py",
    # Environment, processes and connections
    "environ", "getenv", "putenv", "system", "popen", "connection", "password",
    # Files
    "HDFStore", "ExcelFile", "ExcelWriter", "DataSource", "memmap", "savefig",
    "imread", "imsave", "tofile", "fromfile", "genfromtxt", "fromregex",
    "open_memmap", "lib", "canvas",
}  # fmt: skip

# Attributes that read a string built at run time as code or as attribute
# names: "{0.__class__}".format(1), df.query("@pd.io..."). Only as attributes:
# a variable named query is fine.
BLOCKED_ATTRIBUTES = {"format", "format_map", "query", "eval"}

# Prefixes of functions that read or write files (read_csv, load, to_csv,
# a figure canvas' print_png).
BLOCKED_PREFIXES = ("read_", "load", "save", "to_", "print_")

# The to_ functions that only convert, without a file.
ALLOWED_TO = {
    "to_string", "to_dict", "to_frame", "to_list", "to_numpy", "to_datetime",
    "to_numeric", "to_timedelta", "to_period", "to_timestamp", "to_pydatetime",
}  # fmt: skip

# The env vars whose values must never be posted. Shorter values (under 8
# characters) are skipped: they could match an ordinary word or number.
SECRET_ENV_VARS = (
    "OPENAI_API_KEY",
    "SLACK_BOT_TOKEN",
    "SLACK_APP_TOKEN",
    "SLACK_SIGNING_SECRET",
    "DB_PASS",
    "DB_USER",
    "DB_HOST",
)
MIN_SECRET_LENGTH = 8


def raise_blocked(name: str) -> None:
    """Raise the error for a blocked name or attribute."""
    raise GuardrailError(
        f"Don't use {name}: get the data only with execute_sql_query and "
        "work on the result with pandas."
    )


def check_name(name: str) -> None:
    """Raise if an attribute or imported name is not allowed in the code."""
    blocked = (
        name.startswith("_")
        or name in BLOCKED_NAMES
        or (name.startswith(BLOCKED_PREFIXES) and name not in ALLOWED_TO)
    )
    if blocked:
        raise_blocked(name)


def check_variable(name: str) -> None:
    """Raise if a plain name (a variable or builtin) is not allowed.

    Only blocked names and names starting with ``__`` (``__import__``). The
    ``_`` and file prefix rules are for attributes and imports: a variable
    named ``_``, ``_tmp`` or ``loaded`` is the code's own, and a file
    function can only be reached as an attribute or an import.
    """
    if name.startswith("__") or name in BLOCKED_NAMES:
        raise_blocked(name)


def check_code(code: str) -> None:
    """Check the code PandasAI wants to run.

    Parameters
    ----------
    code : str
        The generated Python code.

    Raises
    ------
    GuardrailError
        If the code imports a module other than pandas, numpy, datetime or
        math, uses a ``match`` statement, a blocked name or attribute, or a
        string with ``__``
        (a format string can reach attributes by name, as in
        ``"{0.__class__}"``).
    """
    try:
        tree = ast.parse(code)
    except SyntaxError as error:
        raise GuardrailError("The code could not be parsed.") from error
    for node in ast.walk(tree):
        # A class pattern (case object(io=x)) reads attributes by name, with
        # no attribute node for the checks below to see.
        if isinstance(node, ast.Match):
            raise GuardrailError("Don't use match statements.")
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            modules = [node.module or ""]
            for alias in node.names:
                check_name(alias.name)
        else:
            modules = []
        for module in modules:
            if module not in ALLOWED_IMPORTS:
                raise GuardrailError(
                    f"Don't import {module}: only pandas, numpy, datetime and "
                    "math are allowed."
                )
        if isinstance(node, ast.Name):
            check_variable(node.id)
        elif isinstance(node, ast.Attribute):
            if node.attr in BLOCKED_ATTRIBUTES:
                raise GuardrailError(
                    f"Don't use .{node.attr}: use f-strings and plain pandas "
                    "filters."
                )
            check_name(node.attr)
        elif isinstance(node, ast.alias) and node.asname:
            check_name(node.asname)
        elif isinstance(node, ast.Constant) and "__" in str(node.value):
            raise GuardrailError("Don't use names with __ in the code.")


def contains_secret(text: str) -> bool:
    """Say whether a text holds the value of one of the bot's secrets.

    Parameters
    ----------
    text : str
        The answer about to be posted.

    Returns
    -------
    bool
        True if the value of a secret env var (8 characters or more) is in it.
    """
    for name in SECRET_ENV_VARS:
        value = os.environ.get(name, "")
        if len(value) >= MIN_SECRET_LENGTH and value in text:
            return True
    return False
