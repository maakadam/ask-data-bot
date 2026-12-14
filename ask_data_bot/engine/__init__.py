"""The Engine: PandasAI v3 on the tables Triage picked, joins included, read-only.

PandasAI pings its telemetry server when it is imported. This package turns
that off before any of its modules import PandasAI: ``main.py`` imports
PandasAI only through this package.
"""

import os

os.environ.setdefault("SCARF_NO_ANALYTICS", "true")
