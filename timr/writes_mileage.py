"""Mileage trips in the canonical SQLite database."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from .api import parse_ref, ref_for
from .billing import format_day, mileage_numbers
from .db import Database
from .writes import WriteError, _when


def _trip(row) -> dict:
    d = dict(row)
    d["ref"] = ref_for("trip", d["id"])
    d["miles"], d["amount"] = mileage_numbers(d)
    d["open"] = d.get("end_miles") is None
    return d


def create_trip(root: Path, fields: dict, body: str = "") -> tuple[str, int]:
    db = Database(root)
    day = format_day(fields.get("date")) or format_day(datetime.now())
    try:
        start_miles = float(fields.get("start_miles") or 0)
        end_miles = float(fields.get("end_miles")) if fields.get("end_miles") not in (None, "") else None
    except (TypeError, ValueError):
        raise WriteError("mileage readings must be numbers") from None
    if end_miles is not None and end_miles < start_miles:
        raise WriteError("end miles must be greater than start miles")
    try:
        rate = float(fields.get("rate")) if fields.get("rate") not in (None, "") else None
    except (TypeError, ValueError):
        raise WriteError("rate must be a number") from None
    miles = round(end_miles - start_miles, 2) if end_miles is not None else 0.0
    amount = round(miles * (rate or 0), 2)
    ident = db.lastrowid(
        "INSERT INTO mileage (date, vehicle, start_miles, end_miles, miles, start_time, "
        "end_date, end_time, client, description, rate, amount, status, bill) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'')",
        day, str(fields.get("vehicle") or ""), start_miles, end_miles, miles,
        str(fields.get("start_time") or ""),
        format_day(fields.get("end_date")) if fields.get("end_date") else "",
        str(fields.get("end_time") or ""),
        str(fields.get("client") or ""), str(fields.get("description") or ""),
        rate, amount, str(fields.get("status") or "pending"))
    return ref_for("trip", ident), ident


def stop_trip(root: Path, ref: str, end_miles, end_time="", description: str | None = None,
              end_date: str = "") -> dict:
    kind, ident = parse_ref(ref)
    if kind != "trip":
        raise WriteError("not a mileage trip")
    db = Database(root)
    rows = db.q("SELECT * FROM mileage WHERE id=?", ident)
    if not rows:
        raise WriteError(f"no such trip: {ref}")
    row = rows[0]
    try:
        end = float(end_miles)
    except (TypeError, ValueError):
        raise WriteError("end miles must be a number") from None
    if end < float(row["start_miles"] or 0):
        raise WriteError("end miles must be greater than start miles")
    miles = round(end - float(row["start_miles"] or 0), 2)
    rate = float(row["rate"] or 0)
    desc = row["description"] if description is None else description.strip()
    db.execute("UPDATE mileage SET end_miles=?, end_date=?, end_time=?, miles=?, amount=?, "
               "description=? WHERE id=?",
               end, format_day(end_date) if end_date else row["date"],
               str(end_time or ""), miles, round(miles * rate, 2), desc, ident)
    return _trip(db.q("SELECT * FROM mileage WHERE id=?", ident)[0])


def set_status(root: Path, ref: str, status: str) -> dict:
    from .writes import STATUSES
    if status not in STATUSES:
        raise WriteError(f"status must be one of {', '.join(STATUSES)}")
    kind, ident = parse_ref(ref)
    if kind != "trip":
        raise WriteError("not a mileage trip")
    db = Database(root)
    if status == "pending":
        db.execute("UPDATE mileage SET status='pending', bill='' WHERE id=?", ident)
    else:
        db.execute("UPDATE mileage SET status=? WHERE id=?", status, ident)
    return _trip(db.q("SELECT * FROM mileage WHERE id=?", ident)[0])


def edit_trip(root: Path, ref: str, fields: dict) -> dict:
    kind, ident = parse_ref(ref)
    if kind != "trip":
        raise WriteError("not a mileage trip")
    db = Database(root)
    rows = db.q("SELECT * FROM mileage WHERE id=?", ident)
    if not rows:
        raise WriteError(f"no such trip: {ref}")
    row = rows[0]
    values = dict(row)
    for key in ("date", "vehicle", "start_miles", "end_miles", "start_time", "end_date",
                "end_time", "client", "description", "rate", "status"):
        if key in fields:
            values[key] = fields[key]
    values["date"] = format_day(values.get("date"))
    values["end_date"] = format_day(values.get("end_date")) if values.get("end_date") else ""
    miles, amount = mileage_numbers(values)
    db.execute("UPDATE mileage SET date=?, vehicle=?, start_miles=?, end_miles=?, miles=?, "
               "start_time=?, end_date=?, end_time=?, client=?, description=?, rate=?, amount=?, "
               "status=? WHERE id=?",
               values["date"], values["vehicle"], float(values["start_miles"] or 0),
               float(values["end_miles"]) if values.get("end_miles") not in (None, "") else None,
               miles, values["start_time"], values["end_date"], values["end_time"], values["client"],
               values["description"],
               float(values["rate"]) if values.get("rate") not in (None, "") else None,
               amount, values["status"], ident)
    return _trip(db.q("SELECT * FROM mileage WHERE id=?", ident)[0])
