"""Strict, predictable local wall-clock date/time parsing.

Every accepted form is explicit:

  now | today [HH:MM] | yesterday [HH:MM] | tomorrow [HH:MM]
  YYYY-MM-DD [HH:MM]  |  YYYYMONDD [HH:MM]  |  HH:MM (today)

A date without a clock time uses the current time of day (never midnight).
Times are 24-hour HH:MM; seconds are dropped. No fuzzy parsing.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta

from .model import parse_day

_CLOCK = re.compile(r"^(\d{1,2})(?::(\d{2}))?\s*(am|pm)?$", re.I)
_WHEN = re.compile(
    r"^(?P<day>\d{4}(?:-\d{2}-\d{2}|-?[A-Za-z]{3}-?\d{1,2}))"
    r"(?:[T\s-]+(?P<clock>\d{1,2}:\d{2}))?$", re.I
)


def clock(text: str) -> time | None:
    m = _CLOCK.match(str(text or "").strip())
    if not m:
        return None
    hour, minute, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if ap:
        if not 1 <= hour <= 12:
            return None
        hour = (hour % 12) + (12 if ap == "pm" else 0)
    try:
        return time(hour, minute)
    except ValueError:
        return None


def parse_when(text, now: datetime | None = None) -> datetime | None:
    """Parse an explicit local datetime, or None if it isn't valid."""
    now = (now or datetime.now()).replace(second=0, microsecond=0)
    s = str(text or "").strip()
    if not s:
        return None
    low = " ".join(s.lower().split())
    if low == "now":
        return now

    for word, offset in (("yesterday", -1), ("today", 0), ("tomorrow", 1)):
        if low == word or low.startswith(word + " "):
            tm = clock(s[len(word):].strip())
            if low != word and tm is None:
                return None
            return datetime.combine(now.date() + timedelta(days=offset), tm or now.time())

    tm = clock(s)
    if tm:
        return datetime.combine(now.date(), tm)

    m = _WHEN.match(s)
    if not m:
        return None
    day = parse_day(m.group("day"))
    if day is None:
        return None
    tm = clock(m.group("clock")) if m.group("clock") else now.time()
    if tm is None:
        return None
    return datetime.combine(day, tm)
