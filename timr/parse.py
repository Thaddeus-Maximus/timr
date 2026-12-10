"""The one line format in a person's .md file, plus date/time input (spec §3).

    @2026-12-02 09:00-11:30 THF/SSACT - reviewed the lease #billed

A trailing ``-`` with no end time is a running entry. Lines that don't start with
``@`` are ignored (headings, comments). Anything an ``@`` line gets wrong is a
warning, not a reason to stop reading the rest of the file.
"""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta

from dateutil import parser as du

from .model import Entry, Warning, format_day, parse_day

STATUS_TAGS = {"billed", "ate"}
_LINE = re.compile(
    r"^@\s*(?P<day>\d{4}(?:-?[A-Za-z]{3}-?\d{1,2}|-\d{2}-\d{2}))\s+(?P<start>\d{1,2}:\d{2})"
    r"\s*(?P<endpart>-\s*\d{1,2}:\d{2}|-)?(?:\s+|$)"
    r"(?P<job>\S+)(?:\s+(?P<desc>.*))?$"
)
_TAG = re.compile(r"#([A-Za-z]+)\b")
_BILL = re.compile(r"\s*\[bill:\s*([^\]]+)\]\s*$", re.I)
_LEADING_DASH = re.compile(r"^\s*[—–-]\s*")


def _clock(text: str) -> time | None:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", text.strip())
    if not m:
        return None
    try:
        return time(int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None


def parse_time(text: str) -> time | None:
    """A wall-clock time: `09:00`, `9am`, `9:30pm`, `2130`."""
    t = text.strip()
    if not t:
        return None
    got = _clock(t)
    if got:
        return got
    try:
        return du.parse(t, default=datetime(2000, 1, 1)).time().replace(second=0, microsecond=0)
    except (ValueError, OverflowError):
        return None


def parse_when(text: str, now: datetime | None = None) -> datetime | None:
    """Any reasonable date/time for `--at` or a web form, relative to `now`."""
    now = now or datetime.now()
    now = now.replace(second=0, microsecond=0)
    t = text.strip()
    if not t:
        return None
    low = " ".join(t.lower().split())
    if low == "now":
        return now
    for word, days in (("yesterday", -1), ("today", 0), ("tomorrow", 1)):
        if low == word or low.startswith(word + " "):
            rest = t[len(word):].strip()
            tm = parse_time(rest) if rest else time(now.hour, now.minute)
            if tm is None:
                return None
            return datetime.combine(now.date() + timedelta(days=days), tm)
    try:
        return du.parse(t, default=now).replace(second=0, microsecond=0)
    except (ValueError, OverflowError):
        return None


def parse_line(raw: str, path: str, line: int, user: str = "") -> tuple[Entry | None, list[Warning]]:
    """One line → (entry, warnings). Non-`@` lines give (None, [])."""
    raw = raw.rstrip("\r\n")
    if not raw.lstrip().startswith("@"):
        return None, []
    warnings: list[Warning] = []
    m = _LINE.match(raw.strip())
    if not m:
        return None, [Warning(path, line, "bad-line", "error",
                              "expected: @YYYY-MM-DD HH:MM[-HH:MM] JOB [description]")]
    day = parse_day(m.group("day"))
    if day is None:
        return None, [Warning(path, line, "bad-date", "error", f"not a date: {m.group('day')}")]
    start = _clock(m.group("start"))
    if start is None:
        return None, [Warning(path, line, "bad-time", "error", f"not a time: {m.group('start')}")]
    endpart = m.group("endpart") or ""
    end = _clock(endpart[1:].strip()) if len(endpart) > 1 else None
    if len(endpart) > 1 and end is None:
        return None, [Warning(path, line, "bad-time", "error", f"not an end time: {endpart}")]
    job = m.group("job").strip()
    if not job:
        return None, [Warning(path, line, "missing-job", "error", "an entry needs a job code")]

    desc = m.group("desc") or ""
    mark = _BILL.search(desc)
    bill = mark.group(1).strip() if mark else ""
    desc = _BILL.sub("", desc).strip()
    desc = _LEADING_DASH.sub("", desc).strip()
    tags = [t.lower() for t in _TAG.findall(raw)]
    statuses = [t for t in tags if t in STATUS_TAGS]
    if len(set(statuses)) > 1:
        warnings.append(Warning(path, line, "both-status", "warning",
                                "entry has both #billed and #ate; treated as billed"))
    status = "billed" if "billed" in statuses or bill else ("ate" if "ate" in statuses else "pending")
    desc = _TAG.sub(lambda mm: "" if mm.group(1).lower() in STATUS_TAGS else mm.group(0), desc)
    desc = " ".join(desc.split())

    start_dt = datetime.combine(day, start)
    end_dt = None
    if end is not None:
        end_dt = datetime.combine(day, end)
        if end_dt < start_dt:      # an entry that crossed midnight
            end_dt += timedelta(days=1)
        if end_dt == start_dt:
            warnings.append(Warning(path, line, "zero-length", "warning", "start and end are the same"))
    entry = Entry(user, path, line, day, start_dt, end_dt, job, desc, status, raw.strip(), bill)
    return entry, warnings


def parse_text(text: str, path: str = "times.md", user: str = "") -> tuple[list[Entry], list[Warning]]:
    entries: list[Entry] = []
    warnings: list[Warning] = []
    for n, raw in enumerate(text.splitlines(), 1):
        e, ws = parse_line(raw, path, n, user)
        if e:
            entries.append(e)
        warnings.extend(ws)
    return entries, warnings


def format_line(day: date, start: time, end: time | None, job: str,
                description: str = "", status: str = "pending", bill: str = "") -> str:
    """The canonical text of one entry line."""
    stamp = f"@{format_day(day)} {start:%H:%M}-" + (f"{end:%H:%M}" if end else "")
    out = f"{stamp} {job.strip()}"
    desc = " ".join(description.split())
    if desc:
        out += f" - {desc.lstrip('—–- ')}"
    if status in STATUS_TAGS:
        out += f" #{status}"
    if bill:
        out += f" [bill: {bill}]"
    return out
