"""Shared test setup. Pytest loads this before any test module.

PandasAI pings its telemetry server when it is imported. Turning that off here
keeps the tests offline, whichever module imports PandasAI first.
"""

import os

os.environ.setdefault("SCARF_NO_ANALYTICS", "true")
