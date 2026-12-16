"""Mileage trip writes: one atomic Markdown file per trip."""
from __future__ import annotations

from pathlib import Path

from . import billing
from .writes import WriteError


def create_trip(root: Path, fields: dict, body: str = "") -> str:
    billing.ensure_dirs(root)
    existing = {p.stem for p in (root / "mileage").glob("*.md")}
    stem = billing.mileage_stem(fields.get("date"), fields.get("description", ""), existing)
    clean = dict(fields)
    clean["date"] = str(billing.as_date(fields.get("date")) or "")
    clean["status"] = clean.get("status") or "pending"
    try:
        start, end = float(clean.get("start_miles") or 0), float(clean.get("end_miles") or 0)
        if end < start:
            raise WriteError("end miles must be greater than start miles")
    except (TypeError, ValueError):
        raise WriteError("mileage readings must be numbers") from None
    billing.save_mileage(root, stem, clean, body)
    return stem


def set_status(root: Path, name: str, status: str) -> None:
    if status not in billing.STATUS:
        raise WriteError(f"status must be one of {', '.join(billing.STATUS)}")
    trip = billing.load_mileage(root, name)
    if trip is None:
        raise WriteError(f"no such trip: {name}")
    fields = {k: v for k, v in trip.items()
              if k not in ("id", "body", "ref", "miles", "amount")}
    fields["status"] = status
    billing.save_mileage(root, name, fields, trip.get("body", ""))
