"""NYSE trading calendar: which sessions exist and which have finished.

Used to tell a missing day (Yahoo's daily data sometimes skips a session) from
a holiday, and to ignore the partial bar of a session that is still open.
"""
from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

import exchange_calendars as xc
import numpy as np
import pandas as pd

# Yahoo needs a little time after the close before the day's bar is final
SETTLE_MINUTES = 20


@lru_cache(maxsize=1)
def nyse():
    return xc.get_calendar("XNYS")


def last_complete_session(now: pd.Timestamp | None = None) -> date:
    """The latest session that closed at least SETTLE_MINUTES before `now` (UTC)."""
    now = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now).tz_convert("UTC")
    cal = nyse()
    s = cal.minute_to_past_session(now) if not cal.is_open_on_minute(now) else cal.minute_to_session(now)
    for _ in range(10):
        if cal.session_close(s) + pd.Timedelta(minutes=SETTLE_MINUTES) <= now:
            return s.date()
        s = cal.previous_session(s)
    raise RuntimeError("no completed session found")


def sessions(start: date, end: date) -> list[date]:
    return [d.date() for d in nyse().sessions_in_range(pd.Timestamp(start), pd.Timestamp(end))]


def sessions_until(start: date, end: date) -> int:
    """Sessions after `start` up to and including `end`.

    Past the calendar's range (about a year ahead), weekdays are counted instead.
    """
    if end <= start:
        return 0
    cal = nyse()
    first, last = cal.first_session.date(), cal.last_session.date()
    lo = max(start, first)
    n = len([d for d in sessions(lo, min(end, last)) if d > start]) if lo <= min(end, last) else 0
    if end > last:
        n += int(np.busday_count(max(start, last) + timedelta(days=1), end + timedelta(days=1)))
    return n
