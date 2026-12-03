"""Entries and warnings: the shape of parsed data (spec §4)."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime


def round_minutes(minutes: float, rounding: int) -> float:
    """Round up to the configured increment, so short entries never vanish."""
    if not rounding:
        return minutes
    return math.ceil(minutes / rounding) * rounding


@dataclass
class Warning:
    path: str
    line: int
    code: str
    severity: str
    message: str

    @property
    def ref(self) -> str:
        return f"{self.path}:{self.line}"


@dataclass
class Entry:
    user: str
    path: str
    line: int                    # 1-based line in the person's file
    day: date
    start: datetime
    end: datetime | None         # None while the timer is running
    job: str
    description: str
    status: str                  # pending | billed | ate
    raw: str
    bill: str = ""               # bill id from a [bill: INV-...] marker

    @property
    def ref(self) -> str:
        return f"{self.path}:{self.line}"

    @property
    def open(self) -> bool:
        return self.end is None

    def minutes(self) -> float | None:
        if self.end is None:
            return None
        return (self.end - self.start).total_seconds() / 60

    def rounded_minutes(self, rounding: int = 0) -> float | None:
        m = self.minutes()
        if m is None:
            return None
        return round_minutes(m, rounding)

    def duration(self, rounding: int = 0) -> str:
        m = self.rounded_minutes(rounding)
        if m is None:
            return "running"
        h, mm = divmod(int(round(m)), 60)
        if h and mm:
            return f"{h}h {mm}m"
        if h:
            return f"{h}h"
        return f"{mm}m"


def duration_text(minutes: float | None, rounding: int = 0) -> str:
    if minutes is None:
        return "running"
    minutes = round_minutes(minutes, rounding)
    h, mm = divmod(int(round(minutes)), 60)
    if h and mm:
        return f"{h}h {mm}m"
    if h:
        return f"{h}h"
    return f"{mm}m"
