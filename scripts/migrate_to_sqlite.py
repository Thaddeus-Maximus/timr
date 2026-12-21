"""One-time migration: legacy Markdown files -> canonical timr.sqlite.

    cd D:/HE/timr/data && python ../scripts/migrate_to_sqlite.py [--force]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from timr import billing
from timr.db import Database
from timr.parse import parse_text
from timr.paths import data_root, users


def main(argv=None):
    argv = list(argv if argv is not None else sys.argv[1:])
    root = data_root()
    force = "--force" in argv
    db = Database(root)
    if db.q1("SELECT count(*) FROM entries") and not force:
        print("database already has entries; rerun with --force to replace")
        return 1

    for table in ("bill_lines", "payments", "bill_entries", "bill_items", "bill_mileage",
                  "bills", "entries", "items", "mileage", "clients", "people"):
        db.execute(f"DELETE FROM {table}")

    for name in users(root):
        db.execute("INSERT INTO people (id) VALUES (?)", name)

    entry_ids: dict[str, int] = {}
    for name in users(root):
        path = root / f"{name}.md"
        entries, _ = parse_text(path.read_text(encoding="utf-8-sig"), path.name, name)
        for e in entries:
            cur = db.execute(
                "INSERT INTO entries (user, job, description, start, end, status, billed_by) "
                "VALUES (?,?,?,?,?,?,?)",
                e.user, e.job, e.description, e.start.strftime("%Y-%m-%dT%H:%M"),
                e.end.strftime("%Y-%m-%dT%H:%M") if e.end else None, e.status, e.bill)
            entry_ids[e.ref] = cur.lastrowid

    item_ids: dict[str, int] = {}
    folder = root / "items"
    if folder.exists():
        for p in sorted(folder.glob("*.md")):
            i = billing.load_item(root, p.stem)
            cur = db.execute(
                "INSERT INTO items (date, description, vendor, client, job, amount, markup, "
                "status, receipt, bill) VALUES (?,?,?,?,?,?,?,?,?,?)",
                billing.format_day(i.get("date")), i.get("description", ""), i.get("vendor", ""),
                i.get("client", ""), i.get("job", ""), float(i.get("amount") or 0),
                float(i.get("markup")) if i.get("markup") not in (None, "") else None,
                i.get("status", "pending"), i.get("receipt", ""), i.get("bill", ""))
            item_ids[f"items/{p.stem}.md"] = cur.lastrowid

    trip_ids: dict[str, int] = {}
    folder = root / "mileage"
    if folder.exists():
        for p in sorted(folder.glob("*.md")):
            t = billing.load_mileage(root, p.stem)
            miles, amount = billing.mileage_numbers(t)
            cur = db.execute(
                "INSERT INTO mileage (date, vehicle, start_miles, end_miles, miles, start_time, "
                "end_date, end_time, client, description, rate, amount, status, bill) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                billing.format_day(t.get("date")), t.get("vehicle", ""),
                float(t.get("start_miles") or 0),
                float(t.get("end_miles")) if t.get("end_miles") not in (None, "") else None,
                miles, t.get("start_time", ""), t.get("end_date", ""),
                t.get("end_time", ""), t.get("client", ""),
                t.get("description", ""),
                float(t.get("rate")) if t.get("rate") not in (None, "") else None,
                amount, t.get("status", "pending"), t.get("bill", ""))
            trip_ids[f"mileage/{p.stem}.md"] = cur.lastrowid

    folder = root / "clients"
    if folder.exists():
        for p in sorted(folder.glob("*.md")):
            c = billing.load_client(root, p.stem)
            db.execute(
                "INSERT INTO clients (id, name, address, contact, email, phone, terms, rate, "
                "markup, prefixes, mileage_rate, mileage_rates, rates) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                c["id"], c.get("name", ""), c.get("address", ""), c.get("contact", ""),
                c.get("email", ""), c.get("phone", ""), c.get("terms", ""),
                float(c.get("rate") or 0), float(c.get("markup") or 0),
                json.dumps(billing.client_prefixes(c)),
                float(c.get("mileage_rate") or 0), json.dumps(c.get("mileage_rates") or {}),
                json.dumps(c.get("rates") or {}))

    folder = root / "bills"
    if folder.exists():
        for p in sorted(folder.glob("*.md")):
            b = billing.load_bill(root, p.stem)
            number = b.get("number") or p.stem
            totals = billing.bill_totals(b)
            db.execute(
                "INSERT INTO bills (number, client, project, status, issued, due, terms, "
                "client_snapshot, sender_snapshot, notes) VALUES (?,?,?,?,?,?,?,?,?,?)",
                number, b.get("client", ""), b.get("project", ""), b.get("status", "draft"),
                billing.format_day(b.get("issued")), billing.format_day(b.get("due")),
                b.get("terms", ""), json.dumps(b.get("client_snapshot") or {}),
                json.dumps(b.get("sender_snapshot") or {}), b.get("notes", ""))
            for ref in b.get("entries") or []:
                if ref in entry_ids:
                    db.execute("INSERT INTO bill_entries VALUES (?,?)", number, entry_ids[ref])
            for ref in b.get("items") or []:
                if ref in item_ids:
                    db.execute("INSERT INTO bill_items VALUES (?,?)", number, item_ids[ref])
            for ref in b.get("mileage") or []:
                if ref in trip_ids:
                    db.execute("INSERT INTO bill_mileage VALUES (?,?)", number, trip_ids[ref])
            for n, line in enumerate(b.get("lines") or [], 1):
                db.execute(
                    "INSERT INTO bill_lines VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    number, n, line.get("kind", "item"), line.get("job", ""),
                    line.get("description", ""), float(line.get("hours") or 0),
                    float(line.get("rate") or 0), float(line.get("qty") or 0),
                    float(line.get("unit_price") or 0), float(line.get("markup") or 0),
                    float(line.get("miles") or 0), float(line.get("amount") or 0),
                    int(bool(line.get("show", 1))))
            for n, pay in enumerate(b.get("payments") or [], 1):
                db.execute("INSERT INTO payments VALUES (?,?,?,?,?,?)", number, n,
                           billing.format_day(pay.get("date")), float(pay.get("amount") or 0),
                           pay.get("method", ""), pay.get("note", ""))

    print(f"migrated {len(entry_ids)} hours, {len(item_ids)} items, {len(trip_ids)} trips, "
          f"{db.q1('SELECT count(*) FROM bills')} bills")
    return 0


if __name__ == "__main__":
    sys.exit(main())
