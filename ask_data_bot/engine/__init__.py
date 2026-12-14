"""The Engine: PandasAI v3 on the tables Triage picked, joins included, read-only.

PandasAI pings its telemetry server on import; this turns that off before any
module here imports it.
"""

import os

os.environ.setdefault("SCARF_NO_ANALYTICS", "true")
