"""Every write is a plain, atomic rewrite of one line in a person's .md file (spec §6)."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path

from .model import Entry
from .parse import format_line, parse_line, parse_text, parse_when
from .paths import user_path

_STATUSES = ("pending", "billed", "ate")
_BAD_JOB = re.compile(r"\s|#")


class WriteError(ValueError):
    pass


def read_lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    return path.read_text(encoding="utf-8-sig").splitlines()


def write_lines(path: Path, lines: list[str]) -> None:
    from .paths import atomic_write
    atomic_write(path, "\n".join(lines) + ("\n" if lines else ""))


def parse_ref(root: Path, ref: str, user: str = "") -> tuple[Path, str, int]:
    """`Thad.md:3` → (path, 'Thad', 3). A bare `3` means the given user's file."""
    ref = ref.strip()
    if ":" in ref:
        name, _, n = ref.rpartition(":")
        if not name.lower().endswith(".md"):
            raise WriteError(f"{ref!r} doesn't name a person's .md file")
        try:
            path = user_path(root, Path(name).stem)
        except ValueError as e:
            raise WriteError(str(e)) from None
        if path.name != name:
            raise WriteError(f"{name} isn't a person's file")
        user = path.stem
    else:
        try:
            path = user_path(root, user)
        except ValueError as e:
            raise WriteError(str(e)) from None
        n = ref
    try:
        line = int(n)
    except ValueError:
        raise WriteError(f"{ref!r} is not a line number") from None
    lines = read_lines(path)
    if not 1 <= line <= len(lines):
        raise WriteError(f"no line {line} in {path.name}")
    return path, user, line


def _check_job(job: str) -> str:
    job = job.strip()
    if not job or _BAD_JOB.search(job):
        raise WriteError("a job code must be non-empty text without spaces or #")
    return job


def _entry_at(lines: list[str], path: Path, user: str, line: int) -> Entry:
    e, _ = parse_line(lines[line - 1], path.name, line, user)
    if e is None:
        raise WriteError(f"line {line} is not a time entry")
    return e


def _open_line(root: Path, user: str) -> tuple[Path, list[str], int, Entry]:
    path = user_path(root, user)
    lines = read_lines(path)
    entries, _ = parse_text("\n".join(lines), path.name, user)
    opens = [e for e in entries if e.open]
    if not opens:
        raise WriteError(f"no timer is running for {user}")
    if len(opens) > 1:
        raise WriteError(f"{len(opens)} timers are running for {user}; fix the extra lines first")
    e = opens[-1]
    return path, lines, e.line, e


def start(root: Path, user: str, job: str, description: str = "",
          at: datetime | None = None, now: datetime | None = None) -> tuple[str, int]:
    """Append an open entry for `user`. → (ref, line number)."""
    now = now or datetime.now()
    job = _check_job(job)
    path = user_path(root, user)
    lines = read_lines(path)
    entries, _ = parse_text("\n".join(lines), path.name, user)
    if any(e.open for e in entries):
        raise WriteError(f"{user} already has a timer running; stop it first")
    if at is None:
        at = now
    at = at.replace(second=0, microsecond=0)
    if at > now + timedelta(minutes=5):
        raise WriteError(f"{at:%d %b %Y %H:%M} is in the future")
    text = format_line(at.date(), at.time().replace(second=0, microsecond=0), None, job, description)
    lines.append(text)
    write_lines(path, lines)
    return f"{path.name}:{len(lines)}", len(lines)


def stop(root: Path, user: str, at: datetime | None = None,
         now: datetime | None = None, description: str | None = None) -> Entry:
    """Close `user`'s running entry at `at` (default: now)."""
    now = now or datetime.now()
    path, lines, line, e = _open_line(root, user)
    at = (at or now).replace(second=0, microsecond=0)
    if at > now + timedelta(minutes=5):
        raise WriteError(f"{at:%d %b %Y %H:%M} is in the future")
    end = at.time().replace(second=0, microsecond=0)
    if at.date() == e.day and at < e.start:
        raise WriteError("stop time is before the start time")
    if at.date() < e.day:
        raise WriteError("stop time is before the start time")
    new_desc = e.description if description is None else description.strip()
    lines[line - 1] = format_line(e.day, e.start.time().replace(second=0, microsecond=0),
                                  end, e.job, new_desc, e.status, e.bill)
    write_lines(path, lines)
    entries, _ = parse_text("\n".join(lines), path.name, user)
    return next(x for x in entries if x.line == line)


def delete(root: Path, user: str, ref: str) -> None:
    """Remove one time entry. Billed entries must be freed by voiding the bill."""
    path, user, line = parse_ref(root, ref, user)
    lines = read_lines(path)
    e = _entry_at(lines, path, user, line)
    if e.bill or e.status == "billed":
        raise WriteError(f"entry is on a bill; void {e.bill or 'the bill'} first")
    del lines[line - 1]
    write_lines(path, lines)


def mark(root: Path, user: str, ref: str, status: str) -> Entry:
    """Set an entry's exclusive status: pending, billed or ate."""
    if status not in _STATUSES:
        raise WriteError(f"status must be one of {', '.join(_STATUSES)}")
    path, user, line = parse_ref(root, ref, user)
    lines = read_lines(path)
    e = _entry_at(lines, path, user, line)
    lines[line - 1] = format_line(e.day, e.start.time().replace(second=0, microsecond=0),
                                  e.end.time().replace(second=0, microsecond=0) if e.end else None,
                                  e.job, e.description, status,
                                  "" if status in ("pending", "ate") else e.bill)
    write_lines(path, lines)
    updated, _ = parse_text("\n".join(lines), path.name, user)
    return next(x for x in updated if x.line == line)


def edit(root: Path, user: str, ref: str, *, job: str | None = None,
         description: str | None = None, start: str | None = None,
         end: str | None = None, status: str | None = None) -> Entry:
    """Change any field of one entry. An empty `end` makes it a running entry."""
    path, user, line = parse_ref(root, ref, user)
    lines = read_lines(path)
    e = _entry_at(lines, path, user, line)
    ref_dt = datetime.combine(e.day, e.start.time())
    new_job = _check_job(job) if job is not None else e.job
    new_desc = description if description is not None else e.description
    new_status = status if status is not None else e.status
    if new_status not in _STATUSES:
        raise WriteError(f"status must be one of {', '.join(_STATUSES)}")
    new_start = parse_when(start, ref_dt) if start else e.start
    if new_start is None:
        raise WriteError(f"can't read start time: {start!r}")
    new_end = e.end
    if end is not None:
        if not end.strip():
            new_end = None
        else:
            new_end = parse_when(end, ref_dt)
            if new_end is None:
                raise WriteError(f"can't read end time: {end!r}")
    lines[line - 1] = format_line(new_start.date(), new_start.time().replace(second=0, microsecond=0),
                                  new_end.time().replace(second=0, microsecond=0) if new_end else None,
                                  new_job, new_desc, new_status,
                                  "" if new_status in ("pending", "ate") else e.bill)
    write_lines(path, lines)
    updated, _ = parse_text("\n".join(lines), path.name, user)
    return next(x for x in updated if x.line == line)


def add(root: Path, user: str, job: str, description: str, start: str, end: str,
        status: str = "pending", now: datetime | None = None) -> tuple[str, int]:
    """Append a completed entry by hand (back-dated data entry)."""
    now = now or datetime.now()
    job = _check_job(job)
    if status not in _STATUSES:
        raise WriteError(f"status must be one of {', '.join(_STATUSES)}")
    a = parse_when(start, now)
    b = parse_when(end, now)
    if a is None or b is None:
        raise WriteError("both start and end must be real times")
    if b < a:
        b += timedelta(days=1)
    if a > now + timedelta(minutes=5):
        raise WriteError(f"{a:%d %b %Y %H:%M} is in the future")
    path = user_path(root, user)
    lines = read_lines(path)
    text = format_line(a.date(), a.time().replace(second=0, microsecond=0),
                       b.time().replace(second=0, microsecond=0), job, description, status)
    lines.append(text)
    write_lines(path, lines)
    return f"{path.name}:{len(lines)}", len(lines)
