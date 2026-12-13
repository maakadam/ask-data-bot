"""The bot's fixed settings, shared by Triage, the Engine and Output.

Secrets and per-machine values (tokens, the database login, the allowed
channels) are env vars, not here.

``ANALYSIS_DATE`` is one hard-coded date for the whole bot: the last day of
the data snapshot. "Today", "this month" and "last month" are read from it,
never from the real date. The data is a fixed snapshot, so the date only
changes if the data does.
"""

import datetime

ANALYSIS_DATE = datetime.date(2026, 9, 24)


def last_complete_month(analysis_date: datetime.date = ANALYSIS_DATE) -> str:
    """Return the month before the analysis date's month, as "August 2026"."""
    month_end = analysis_date.replace(day=1) - datetime.timedelta(days=1)
    return month_end.strftime("%B %Y")
