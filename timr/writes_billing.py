"""Billing writes against the canonical SQLite database."""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path

from . import billing
from .api import parse_ref, ref_for
from .config import load as load_config
from .db import Database
from .paths import atomic_write
from .writes import WriteError, STATUSES


def under_item(root: Path, name: str) -> Path:
    folder = (root / "items").resolve()
    p = (folder / name).resolve()
    if p.parent != folder:
        raise WriteError("receipt is outside the items folder")
    return p


def save_client(root: Path, name: str, fields: dict, body: str = "") -> str:
    name = " ".join(str(name or "").split()).strip()
    if not name or any(c in name for c in '\\/:*?"<>|.'):
        raise WriteError("client name can't be empty or contain path characters")
    db = Database(root)
    prefixes = fields.get("prefixes") or []
    if isinstance(prefixes, str):
        prefixes = [x.strip() for x in re.split(r"[,\n]", prefixes) if x.strip()]
    mileage_rates = fields.get("mileage_rates") or {}
    if isinstance(mileage_rates, str):
        mileage_rates = json.loads(mileage_rates or "{}")
    db.execute(
        "INSERT INTO clients (id, name, address, contact, email, phone, terms, rate, markup, "
        "prefixes, mileage_rate, mileage_rates, rates) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET name=excluded.name, address=excluded.address, "
        "contact=excluded.contact, email=excluded.email, phone=excluded.phone, "
        "terms=excluded.terms, rate=excluded.rate, markup=excluded.markup, "
        "prefixes=excluded.prefixes, mileage_rate=excluded.mileage_rate, "
        "mileage_rates=excluded.mileage_rates, rates=excluded.rates",
        name, str(fields.get("name") or ""), str(fields.get("address") or ""),
        str(fields.get("contact") or ""), str(fields.get("email") or ""),
        str(fields.get("phone") or ""), str(fields.get("terms") or ""),
        float(fields.get("rate") or 0), float(fields.get("markup") or 0),
        json.dumps(prefixes), float(fields.get("mileage_rate") or 0),
        json.dumps(mileage_rates), json.dumps(fields.get("rates") or {}))
    return name


def create_item(root: Path, fields: dict, body: str = "",
                receipt_name: str = "", receipt_data: bytes | None = None) -> tuple[str, int]:
    db = Database(root)
    day = billing.format_day(fields.get("date")) or billing.format_day(date.today())
    receipt = ""
    if receipt_data:
        suffix = Path(receipt_name or "").suffix.lower() or ".jpg"
        if suffix not in (".jpg", ".jpeg", ".png", ".pdf", ".gif", ".webp", ".heic"):
            raise WriteError(f"unsupported receipt type: {suffix}")
        folder = root / "items"
        folder.mkdir(exist_ok=True)
        existing = len(list(folder.glob("*.md"))) + 1
        receipt = f"receipt-{day}-{existing}{suffix}"
        (folder / receipt).write_bytes(receipt_data)
    ident = db.lastrowid(
        "INSERT INTO items (date, description, vendor, client, job, amount, markup, status, "
        "receipt, bill) VALUES (?,?,?,?,?,?,?,?,?,'')",
        day, str(fields.get("description") or ""), str(fields.get("vendor") or ""),
        str(fields.get("client") or ""), str(fields.get("job") or ""),
        float(fields.get("amount") or 0),
        float(fields["markup"]) if fields.get("markup") not in (None, "") else None,
        str(fields.get("status") or "pending"), receipt)
    return ref_for("item", ident), ident


def update_item(root: Path, ref: str, fields: dict,
                receipt_name: str = "", receipt_data: bytes | None = None) -> dict:
    kind, ident = parse_ref(ref)
    if kind != "item":
        raise WriteError("not an item")
    db = Database(root)
    rows = db.q("SELECT * FROM items WHERE id=?", ident)
    if not rows:
        raise WriteError(f"no such item: {ref}")
    row = rows[0]
    receipt = row["receipt"]
    if receipt_data:
        folder = root / "items"
        folder.mkdir(exist_ok=True)
        suffix = Path(receipt_name or "").suffix.lower() or ".jpg"
        receipt = f"receipt-{row['date']}-{ident}{suffix}"
        (folder / receipt).write_bytes(receipt_data)
    db.execute("UPDATE items SET date=?, description=?, vendor=?, client=?, job=?, amount=?, "
               "markup=?, status=?, receipt=? WHERE id=?",
               billing.format_day(fields.get("date") or row["date"]),
               fields.get("description", ""), fields.get("vendor", ""),
               fields.get("client", ""), fields.get("job", ""),
               float(fields.get("amount") or 0),
               float(fields["markup"]) if fields.get("markup") not in (None, "") else None,
               fields.get("status") or row["status"], receipt, ident)
    return dict(db.q("SELECT * FROM items WHERE id=?", ident)[0])


def set_item_status(root: Path, ref: str, status: str) -> dict:
    if status not in STATUSES:
        raise WriteError(f"status must be one of {', '.join(STATUSES)}")
    kind, ident = parse_ref(ref)
    if kind not in ("item", "trip"):
        raise WriteError("not an item or trip")
    table = "items" if kind == "item" else "mileage"
    db = Database(root)
    if status == "pending":
        db.execute(f"UPDATE {table} SET status='pending', bill='' WHERE id=?", ident)
    else:
        db.execute(f"UPDATE {table} SET status=? WHERE id=?", status, ident)
    return dict(db.q(f"SELECT * FROM {table} WHERE id=?", ident)[0])


def _next_number(root: Path, cfg=None) -> str:
    cfg = cfg or load_config(root)
    fmt = cfg.invoice_format
    pattern = re.escape(fmt).replace(re.escape("{seq:04d}"), r"(\d{4})") \
        .replace(re.escape("{seq}"), r"(\d+)")
    n = cfg.invoice_start()
    for (number,) in Database(root).q("SELECT number FROM bills"):
        m = re.fullmatch(pattern, number)
        if m:
            n = max(n, int(m.group(1)) + 1)
    today = date.today()
    return fmt.format(year=today.year, short_year=today.strftime("%y"), seq=n)


def _clients(db: Database) -> dict[str, dict]:
    out = {}
    for r in db.q("SELECT * FROM clients"):
        c = dict(r)
        c["prefixes"] = json.loads(c.get("prefixes") or "[]")
        c["mileage_rates"] = json.loads(c.get("mileage_rates") or "{}")
        out[c["id"]] = c
    return out


def create_bill(root: Path, refs: list[str], client_id: str | None = None,
                issued: date | None = None, terms: str | None = None,
                notes: str = "") -> str:
    db = Database(root)
    clients = _clients(db)
    selected = {"entry": [], "item": [], "trip": []}
    for ref in refs:
        try:
            kind, ident = parse_ref(ref)
        except ValueError:
            continue
        table = {"entry": "entries", "item": "items", "trip": "mileage"}[kind]
        rows = db.q(f"SELECT * FROM {table} WHERE id=?", ident)
        if rows and (kind == "entry" or rows[0]["status"] in ("pending", "billed", "ate")):
            selected[kind].append(rows[0])

    def client_for(row, kind):
        if kind == "entry":
            return billing.client_for_job(row["job"], list(clients.values()))
        cid = row["client"]
        return clients.get(cid) or billing.client_for_job(row["job"] or "", list(clients.values()))

    mapped = [(client_for(r, k), r, k) for k in selected for r in selected[k]]
    ids = {c["id"] for c, _, _ in mapped if c}
    if not ids:
        raise WriteError("no client matches the selected records; define a client with prefixes")
    if client_id and ids - {client_id}:
        raise WriteError("selected records belong to more than one client")
    if not client_id:
        if len(ids) > 1:
            raise WriteError("selected records span multiple clients; pick one client")
        client_id = ids.pop()
    client = clients.get(client_id)
    if client is None:
        raise WriteError(f"no such client: {client_id}")

    cfg = load_config(root)
    issued = issued or date.today()
    number = _next_number(root, cfg)
    terms = terms or client.get("terms") or cfg.get("default_terms", "net30") or "net30"
    lines = []
    grouped: dict[str, dict] = {}
    for c, row, kind in mapped:
        if not c or c["id"] != client_id or kind != "entry" or row["end"] is None:
            continue
        job = row["job"]
        rate = billing.rate_for(c, job)
        g = grouped.setdefault(job, {"kind": "hours", "job": job, "description": "",
                                     "hours": 0.0, "rate": rate, "show": rate != 0})
        start, end = datetime.fromisoformat(row["start"]), datetime.fromisoformat(row["end"])
        g["hours"] = round(g["hours"] + (end - start).total_seconds() / 3600, 4)
    lines.extend(dict(v, amount=billing.line_amount(v)) for v in grouped.values())
    for c, row, kind in mapped:
        if not c or c["id"] != client_id or kind != "item":
            continue
        item = dict(row)
        item["markup"] = item["markup"] if item["markup"] is not None else cfg.get("default_markup", 0)
        lines.append(billing.item_line(item, client, cfg.get("default_markup", 0)))
    for c, row, kind in mapped:
        if not c or c["id"] != client_id or kind != "trip" or row["end_miles"] is None:
            continue
        lines.append(billing.mileage_line(dict(row), client, issued.year))

    db.execute(
        "INSERT INTO bills (number, client, project, status, issued, due, terms, "
        "client_snapshot, sender_snapshot, notes) VALUES (?,?,?,'draft',?,?,?,?,?,?)",
        number, client_id, "", billing.format_day(issued),
        billing.format_day(billing.due_date(issued, terms)), terms,
        json.dumps({k: client.get(k, "") for k in ("name", "address", "contact", "email", "phone")}),
        json.dumps(cfg.business()), notes or "")
    for row in selected["entry"]:
        if client_for(row, "entry") and client_for(row, "entry")["id"] == client_id:
            db.execute("INSERT INTO bill_entries VALUES (?,?)", number, row["id"])
    for row in selected["item"]:
        c = client_for(row, "item")
        if c and c["id"] == client_id:
            db.execute("INSERT INTO bill_items VALUES (?,?)", number, row["id"])
    for row in selected["trip"]:
        c = client_for(row, "trip")
        if c and c["id"] == client_id:
            db.execute("INSERT INTO bill_mileage VALUES (?,?)", number, row["id"])
    for n, line in enumerate(lines, 1):
        db.execute("INSERT INTO bill_lines VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   number, n, line.get("kind", "item"), line.get("job", ""),
                   line.get("description", ""), float(line.get("hours") or 0),
                   float(line.get("rate") or 0), float(line.get("qty") or 0),
                   float(line.get("unit_price") or 0), float(line.get("markup") or 0),
                   float(line.get("miles") or 0), float(line.get("amount") or 0),
                   int(bool(line.get("show", 1))))
    return number


def create_fixed_bid(root: Path, client_id: str, job: str, description: str,
                     total: float, deposit: float = 0.0, issued: date | None = None,
                     terms: str | None = None, notes: str = "") -> str:
    db = Database(root)
    clients = _clients(db)
    client = clients.get(client_id)
    if client is None:
        raise WriteError(f"no such client: {client_id}")
    if not job:
        raise WriteError("a fixed bid needs a job code")
    cfg = load_config(root)
    issued = issued or date.today()
    terms = terms or client.get("terms") or cfg.get("default_terms", "net30") or "net30"
    number = _next_number(root, cfg)
    price = round(float(total), 2)
    db.execute(
        "INSERT INTO bills (number, client, project, status, issued, due, terms, "
        "client_snapshot, sender_snapshot, notes) VALUES (?,?,?,'draft',?,?,?,?,?,?)",
        number, client_id, job, billing.format_day(issued),
        billing.format_day(billing.due_date(issued, terms)), terms,
        json.dumps({k: client.get(k, "") for k in ("name", "address", "contact", "email", "phone")}),
        json.dumps(cfg.business()), notes or "")
    db.execute("INSERT INTO bill_lines VALUES (?,1,'item',?,?,0,0,1,?,0,0,?,1)",
               number, job, description or "Fixed bid", price, price)
    grouped: dict[str, float] = {}
    matching = []
    for r in db.q("SELECT * FROM entries WHERE status='pending' AND (job=? OR job LIKE ?)",
                  job, job + "/%"):
        if r["end"] is None:
            continue
        start, end = datetime.fromisoformat(r["start"]), datetime.fromisoformat(r["end"])
        grouped[r["job"]] = grouped.get(r["job"], 0.0) + (end - start).total_seconds() / 3600
        matching.append(r["id"])
    for n, (code, hours) in enumerate(grouped.items(), 2):
        db.execute("INSERT INTO bill_lines VALUES (?,?,'hours',?,'',?,0,0,0,0,0,0,0)",
                   number, n, code, round(hours, 4))
    for ident in matching:
        db.execute("INSERT INTO bill_entries VALUES (?,?)", number, ident)
    if deposit:
        db.execute("INSERT INTO payments VALUES (?,1,?,?,'deposit','Deposit')",
                   number, billing.format_day(issued), round(float(deposit), 2))
    return number


def save_bill(root: Path, number: str, fields: dict, body: str = "") -> None:
    db = Database(root)
    rows = db.q("SELECT * FROM bills WHERE number=?", number)
    if not rows:
        raise WriteError(f"no such bill: {number}")
    if rows[0]["status"] in ("sent", "paid", "void"):
        raise WriteError("a sent bill is frozen; void it first")
    client_id = fields.get("client", rows[0]["client"])
    client = _clients(db).get(client_id)
    snapshot = json.dumps({k: client.get(k, "") for k in ("name", "address", "contact", "email", "phone")}) \
        if client else rows[0]["client_snapshot"]
    issued = billing.format_day(fields.get("issued") or rows[0]["issued"])
    terms = fields.get("terms") or rows[0]["terms"]
    due = billing.format_day(billing.due_date(billing.as_date(issued), terms))
    db.execute("UPDATE bills SET client=?, issued=?, due=?, terms=?, client_snapshot=?, notes=? "
               "WHERE number=?", client_id, issued, due, terms, snapshot,
               fields.get("notes", ""), number)
    db.execute("DELETE FROM bill_lines WHERE number=?", number)
    for n, line in enumerate(fields.get("lines") or [], 1):
        db.execute("INSERT INTO bill_lines VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   number, n, line.get("kind", "item"), line.get("job", ""),
                   line.get("description", ""), float(line.get("hours") or 0),
                   float(line.get("rate") or 0), float(line.get("qty") or 0),
                   float(line.get("unit_price") or 0), float(line.get("markup") or 0),
                   float(line.get("miles") or 0), float(line.get("amount") or 0),
                   int(bool(line.get("show", 1))))


def send_bill(root: Path, number: str) -> None:
    db = Database(root)
    rows = db.q("SELECT * FROM bills WHERE number=?", number)
    if not rows:
        raise WriteError(f"no such bill: {number}")
    if rows[0]["status"] != "draft":
        raise WriteError("only a draft can be sent")
    db.execute("UPDATE bills SET status='sent' WHERE number=?", number)
    for (ident,) in db.q("SELECT entry_id FROM bill_entries WHERE number=?", number):
        db.execute("UPDATE entries SET billed_by=?, status='billed' WHERE id=?", number, ident)
    for (ident,) in db.q("SELECT item_id FROM bill_items WHERE number=?", number):
        db.execute("UPDATE items SET bill=?, status='billed' WHERE id=?", number, ident)
    for (ident,) in db.q("SELECT trip_id FROM bill_mileage WHERE number=?", number):
        db.execute("UPDATE mileage SET bill=?, status='billed' WHERE id=?", number, ident)


def void_bill(root: Path, number: str) -> None:
    db = Database(root)
    db.execute("UPDATE bills SET status='void' WHERE number=?", number)
    for (ident,) in db.q("SELECT entry_id FROM bill_entries WHERE number=?", number):
        db.execute("UPDATE entries SET billed_by='', status='pending' WHERE id=?", ident)
    for (ident,) in db.q("SELECT item_id FROM bill_items WHERE number=?", number):
        db.execute("UPDATE items SET bill='', status='pending' WHERE id=?", ident)
    for (ident,) in db.q("SELECT trip_id FROM bill_mileage WHERE number=?", number):
        db.execute("UPDATE mileage SET bill='', status='pending' WHERE id=?", ident)


def delete_bill(root: Path, number: str) -> None:
    db = Database(root)
    rows = db.q("SELECT * FROM bills WHERE number=?", number)
    if not rows:
        raise WriteError(f"no such bill: {number}")
    if rows[0]["status"] != "draft":
        raise WriteError("only a draft bill can be deleted")
    for table in ("bill_lines", "payments", "bill_entries", "bill_items", "bill_mileage", "bills"):
        db.execute(f"DELETE FROM {table} WHERE number=?", number)


def add_payment(root: Path, number: str, paid_on: str, amount: float,
                method: str = "", note: str = "") -> None:
    db = Database(root)
    rows = db.q("SELECT * FROM bills WHERE number=?", number)
    if not rows:
        raise WriteError(f"no such bill: {number}")
    if rows[0]["status"] not in ("sent", "paid"):
        raise WriteError("only a sent bill can take payments")
    n = db.q1("SELECT count(*) FROM payments WHERE number=?", number) + 1
    db.execute("INSERT INTO payments VALUES (?,?,?,?,?,?)", number, n,
               billing.format_day(paid_on), round(float(amount), 2), method, note)
    lines = db.q("SELECT * FROM bill_lines WHERE number=? AND show != 0", number)
    subtotal = sum(float(l["amount"]) for l in lines) if lines else billing.bill_totals(
        {"lines": [dict(l) for l in db.q("SELECT * FROM bill_lines WHERE number=?", number)]})["subtotal"]
    paid = db.q1("SELECT COALESCE(sum(amount),0) FROM payments WHERE number=?", number)
    if paid >= subtotal:
        db.execute("UPDATE bills SET status='paid' WHERE number=?", number)
