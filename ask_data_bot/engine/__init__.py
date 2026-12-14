"""The Engine: PandasAI v3 on the tables Triage picked, joins included, read-only.

PandasAI pings its telemetry server on import; this turns that off first. So
every PandasAI import goes through this package.
"""

import os

os.environ.setdefault("SCARF_NO_ANALYTICS", "true")
