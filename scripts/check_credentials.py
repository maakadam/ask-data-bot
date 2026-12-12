"""Check a branch for credentials before it is pushed. Prints counts, never values.

Usage:
    poetry run python scripts/check_credentials.py          # compare HEAD with origin/main
    poetry run python scripts/check_credentials.py <base>   # compare HEAD with another base

Checks the changes and messages of every commit since <base>, notebooks included.
Exit 0: clean. Exit 1: a secret value from .env, anything shaped like an OpenAI key, a
Slack token or a Postgres URL with a password, a tracked file that must stay local, or a
notebook that is not valid JSON. Exit 2: the check could not run (git failed); that is not a pass.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
# Values from .env that must never be committed. DB_PORT and DB_NAME are left out:
# they are not secret, and 5432 is the default Postgres port.
SECRET_NAMES = [
    "OPENAI_API_KEY",
    "DB_PASS",
    "DB_USER",
    "DB_HOST",
    "SLACK_BOT_TOKEN",
    "SLACK_APP_TOKEN",
    "SLACK_SIGNING_SECRET",
]
SHAPES = {
    # Any OpenAI-style key: sk-..., sk-proj-..., sk-svcacct-...
    "OpenAI key shape": re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    # Slack bot, user and app tokens: xoxb-..., xoxp-..., xapp-...
    "Slack token shape": re.compile(r"\b(?:xox[a-z]|xapp)-[A-Za-z0-9-]{10,}"),
    # A postgresql:// URL that holds user:password@ with a real password. Skips f-string
    # placeholders like {DB_PASS} and the *** that SQLAlchemy prints instead of the password.
    "Postgres URL with password": re.compile(
        r"postgres(?:ql)?(?:\+\w+)?://[^\s:/@]+:(?!\*\*\*@)[^\s@{}]+@"
    ),
}
# Must stay local: datasets/ holds the DB password in PandasAI schema.yaml files, logs can
# hold real questions and results, and CLAUDE.md and handover.md are personal notes.
NEVER_TRACKED = [".env", "datasets", "pandasai.log", "logs", "CLAUDE.md", "handover.md"]


def git(*args: str) -> str:
    result = subprocess.run(["git", *args], capture_output=True, check=True, cwd=ROOT)
    return result.stdout.decode("utf-8", errors="replace")


def secret_values() -> dict:
    """Real values from .env, without putting them in os.environ. Skips empty values
    and values still equal to the .env.example placeholder."""
    env = dotenv_values(ROOT / ".env")
    placeholders = dotenv_values(ROOT / ".env.example")
    values = {}
    for name in SECRET_NAMES:
        value = (env.get(name) or "").strip()
        if value and value != (placeholders.get(name) or "").strip():
            values[name] = value
    return values


def count_value(text: str, value: str) -> int:
    """How often value appears as a whole word: as typed, and JSON-escaped as in a notebook."""
    forms = {value, json.dumps(value, ensure_ascii=False)[1:-1]}
    return sum(
        len(re.findall(rf"(?<![\w-]){re.escape(form)}(?![\w-])", text)) for form in forms
    )


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "origin/main"
    secrets = secret_values()

    try:
        # -p shows the changes of every commit, so a secret committed and removed later is
        # still caught. --format=%B adds the commit messages.
        text = git("log", "-p", "--format=%B", f"{base}..HEAD")
        tracked = git("ls-files", *NEVER_TRACKED).split()
        notebooks = git("ls-files", "*.ipynb").splitlines()
    except (subprocess.CalledProcessError, FileNotFoundError) as error:
        print(f"git failed, so nothing was checked (is '{base}' a branch here? try git fetch): {error}")
        return 2

    hits = []
    for name in SECRET_NAMES:
        if name not in secrets:
            print(f"{name} empty in .env or same as .env.example; not checked by value.")
            continue
        count = count_value(text, secrets[name])
        print(f"{name} value: {count} matches")
        if count:
            hits.append(f"{name} value")

    for label, shape in SHAPES.items():
        count = len(shape.findall(text))
        print(f"{label}: {count} matches")
        if count:
            hits.append(label)

    print(f"tracked {', '.join(NEVER_TRACKED)}: {len(tracked)}")
    if tracked:
        hits.append("tracked local files")

    broken = []
    for path in notebooks:
        try:
            json.loads((ROOT / path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            broken.append(path)
    print(f"notebooks not valid JSON: {len(broken)} of {len(notebooks)} {broken or ''}")
    if broken:
        hits.append("broken notebook")

    if hits:
        print(f"Do not push: {', '.join(hits)}.")
        return 1
    print(f"Clean: no credentials in the commits or messages since {base}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
