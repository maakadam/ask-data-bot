"""Tests for the bot's fixed settings: the analysis date."""

import datetime

from ask_data_bot.config import ANALYSIS_DATE, last_complete_month


def test_analysis_date_is_the_end_of_the_snapshot():
    assert ANALYSIS_DATE == datetime.date(2026, 9, 24)
    assert last_complete_month() == "August 2026"


def test_last_complete_month():
    assert last_complete_month(datetime.date(2026, 1, 5)) == "December 2025"
    assert last_complete_month(datetime.date(2026, 8, 31)) == "July 2026"
