"""Write actions against the canonical SQLite database."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from .api import parse_ref, ref_for
from .db import Database
from .model import duration_text, round_minutes
from .when import parse_when

STATUSES = ("pending", "billed", "ate")


class WriteError(ValueError):
    pass


def _db(root: Path) -> Database:
    return Database(root)


def _entry_dict(row) -> dict:
    d = dict(row)
    m = None
    if d.get("start") and d.get("end"):
        m = (datetime.fromisoformat(d["end"]) - datetime.fromisoformat(d["start"])).total_seconds() / 60
    d["ref"] = ref_for("entry", d["id"])
    d["duration"] = duration_text(m)
    d["job"] = d.get("job") or ""
    d["description"] = d.get("description") or ""
    d["status"] = d.get("status") or "pending"
    return d


def _parse(value, now=None, label: str = "time") -> datetime | None:
    """Parse an optional explicit time; bad input is an error, never ignored."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.replace(second=0, microsecond=0)
    got = parse_when(str(value), now)
    if got is None:
        raise WriteError(f"{label} must be HH:MM, YYYY-MM-DD HH:MM or YYYYMONDD HH:MM")
    return got.replace(second=0, microsecond=0)


def _finish(start: datetime, end: datetime) -> datetime:
    """An earlier end time means overnight; more than a day is a mistake."""
    if end < start:
        end += timedelta(days=1)
    if end - start > timedelta(hours=24):
        raise WriteError("a time entry cannot be longer than 24 hours")
    return end


def start(root: Path, user: str, job: str, description: str = "",
          at=None, now=None) -> tuple[str, int]:
    now = now or datetime.now()
    job = str(job or "").strip()
    if not job or "#" in job or any(c.isspace() for c in job):
        raise WriteError("a job code must be non-empty text without spaces or #")
    at = _parse(at, now, "start time") or now.replace(second=0, microsecond=0)
    if at > now + timedelta(minutes=5):
        raise WriteError(f"{at:%d %b %Y %H:%M} is in the future")
    db = _db(root)
    db.execute("INSERT OR IGNORE INTO people (id) VALUES (?)", user)
    ident = db.lastrowid(
        "INSERT INTO entries (user, job, description, start, end, status, billed_by) "
        "VALUES (?,?,?,?,NULL,'pending','')", user, job, description.strip(),
        at.strftime("%Y-%m-%dT%H:%M"))
    return ref_for("entry", ident), ident


def stop(root: Path, user: str, at=None, now=None,
         description: str | None = None, ref: str | None = None) -> dict:
    now = now or datetime.now()
    db = _db(root)
    if ref:
        kind, ident = parse_ref(ref)
        if kind != "entry":
            raise WriteError("not an hours entry")
        rows = db.q("SELECT * FROM entries WHERE id=? AND end IS NULL", ident)
    else:
        sql = "SELECT * FROM entries WHERE end IS NULL"
        args: list = []
        if user:
            sql += " AND user = ?"
            args.append(user)
        sql += " ORDER BY id DESC LIMIT 1"
        rows = db.q(sql, *args)
    if not rows:
        raise WriteError("no timer is running")
    row = rows[0]
    end = _parse(at, now, "stop time") or now.replace(second=0, microsecond=0)
    if end > now + timedelta(minutes=5):
        raise WriteError(f"{end:%d %b %Y %H:%M} is in the future")
    end = _finish(datetime.fromisoformat(row["start"]), end)
    desc = row["description"] if description is None else description.strip()
    db.execute("UPDATE entries SET end=?, description=? WHERE id=?",
               end.strftime("%Y-%m-%dT%H:%M"), desc, row["id"])
    updated = db.q("SELECT * FROM entries WHERE id=?", row["id"])[0]
    return _entry_dict(updated)


def mark(root: Path, user: str, ref: str, status: str) -> dict:
    if status not in STATUSES:
        raise WriteError(f"status must be one of {', '.join(STATUSES)}")
    kind, ident = parse_ref(ref)
    table = {"entry": "entries", "item": "items", "trip": "mileage"}[kind]
    db = _db(root)
    rows = db.q(f"SELECT * FROM {table} WHERE id=?", ident)
    if not rows:
        raise WriteError(f"no such record: {ref}")
    if status == "pending":
        if kind == "entry":
            db.execute("UPDATE entries SET status='pending', billed_by='' WHERE id=?", ident)
        else:
            db.execute(f"UPDATE {table} SET status='pending', bill='' WHERE id=?", ident)
    else:
        db.execute(f"UPDATE {table} SET status=? WHERE id=?", status, ident)
    row = db.q(f"SELECT * FROM {table} WHERE id=?", ident)[0]
    d = dict(row)
    d["ref"] = ref
    return d


def edit(root: Path, user: str, ref: str, *, job: str | None = None,
         description: str | None = None, start: str | None = None,
         end: str | None = None, status: str | None = None) -> dict:
    kind, ident = parse_ref(ref)
    if kind != "entry":
        raise WriteError("only hours entries are edited here")
    db = _db(root)
    rows = db.q("SELECT * FROM entries WHERE id=?", ident)
    if not rows:
        raise WriteError(f"no such entry: {ref}")
    row = rows[0]
    new_job = str(job).strip() if job is not None else row["job"]
    new_desc = description if description is not None else row["description"]
    new_status = status if status is not None else row["status"]
    if new_status not in STATUSES:
        raise WriteError(f"status must be one of {', '.join(STATUSES)}")
    new_start = datetime.fromisoformat(row["start"])
    if start:
        new_start = _parse(start, new_start, "start time") or new_start
    new_end = datetime.fromisoformat(row["end"]) if row["end"] else None
    if end is not None:
        new_end = _parse(end, new_start, "end time") if str(end).strip() else None
    if new_end:
        new_end = _finish(new_start, new_end)
    db.execute("UPDATE entries SET job=?, description=?, start=?, end=?, status=? WHERE id=?",
               new_job, new_desc, new_start.strftime("%Y-%m-%dT%H:%M"),
               new_end.strftime("%Y-%m-%dT%H:%M") if new_end else None, new_status, ident)
    updated = db.q("SELECT * FROM entries WHERE id=?", ident)[0]
    return _entry_dict(updated)


def delete(root: Path, user: str, ref: str) -> None:
    kind, ident = parse_ref(ref)
    if kind != "entry":
        raise WriteError("only hours entries are deleted here")
    db = _db(root)
    rows = db.q("SELECT * FROM entries WHERE id=?", ident)
    if not rows:
        raise WriteError(f"no such entry: {ref}")
    if rows[0]["billed_by"] or rows[0]["status"] == "billed":
        raise WriteError("entry is on a bill; void the bill first")
    db.execute("DELETE FROM bill_entries WHERE entry_id=?", ident)
    db.execute("DELETE FROM entries WHERE id=?", ident)


def add(root: Path, user: str, job: str, description: str, start: str, end: str,
        status: str = "pending", now=None) -> tuple[str, int]:
    now = now or datetime.now()
    a = _parse(start, now, "start time")
    b = _parse(end, now, "end time")
    if a is None or b is None:
        raise WriteError("both start and end must be real times")
    b = _finish(a, b)
    if a > now + timedelta(minutes=5):
        raise WriteError(f"{a:%d %b %Y %H:%M} is in the future")
    db = _db(root)
    db.execute("INSERT OR IGNORE INTO people (id) VALUES (?)", user)
    ident = db.lastrowid(
        "INSERT INTO entries (user, job, description, start, end, status, billed_by) "
        "VALUES (?,?,?,?,?,?,'')", user, job, description.strip(),
        a.strftime("%Y-%m-%dT%H:%M"), b.strftime("%Y-%m-%dT%H:%M"), status)
    return ref_for("entry", ident), ident
