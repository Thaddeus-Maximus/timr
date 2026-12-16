"""Billing writes: plain, atomic rewrites of client/item/bill Markdown files."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from . import billing
from .paths import atomic_write, user_path
from .parse import format_line, parse_line
from .writes import WriteError, read_lines, write_lines


def _name(value: str, what: str) -> str:
    value = " ".join(str(value or "").split()).strip()
    if not value or any(c in value for c in '\\/:*?"<>|.'):
        raise WriteError(f"{what} name can't be empty or contain \\ / : * ? \" < > | .")
    return value


def under_item(root: Path, name: str) -> Path:
    folder = (root / "items").resolve()
    p = (folder / name).resolve()
    if p.parent != folder:
        raise WriteError("receipt is outside the items folder")
    return p


def save_client(root: Path, name: str, fields: dict, body: str = "") -> str:
    name = _name(name, "client")
    billing.save_client(root, name, fields, body)
    return name


def create_item(root: Path, fields: dict, body: str = "",
                receipt_name: str = "", receipt_data: bytes | None = None) -> str:
    billing.ensure_dirs(root)
    existing = {p.stem for p in (root / "items").glob("*.md")}
    stem = billing.item_stem(fields.get("date"), fields.get("description", ""), existing)
    clean = dict(fields)
    clean["date"] = str(billing.as_date(fields.get("date")) or date.today())
    clean["status"] = clean.get("status") or "pending"
    if receipt_data:
        suffix = Path(receipt_name or "").suffix.lower() or ".jpg"
        if suffix not in (".jpg", ".jpeg", ".png", ".pdf", ".gif", ".webp", ".heic"):
            raise WriteError(f"unsupported receipt type: {suffix}")
        receipt = f"{stem}{suffix}"
        atomic_bytes = (root / "items") / receipt
        atomic_bytes.write_bytes(receipt_data)
        clean["receipt"] = receipt
    billing.save_item(root, stem, clean, body)
    return stem


def set_item_status(root: Path, name: str, status: str) -> None:
    if status not in billing.STATUS:
        raise WriteError(f"status must be one of {', '.join(billing.STATUS)}")
    item = billing.load_item(root, name)
    if item is None:
        raise WriteError(f"no such item: {name}")
    billing.save_item(root, name, {**{k: v for k, v in item.items()
                                      if k not in ("id", "body", "ref")}, "status": status},
                      item.get("body", ""))


def _entries_from_refs(root: Path, refs: list[str]) -> tuple[list[dict], list[dict], list[dict]]:
    hours, items, trips = [], [], []
    for ref in refs:
        ref = str(ref).strip()
        if not ref:
            continue
        if ref.startswith("items/"):
            name = Path(ref).stem
            item = billing.load_item(root, name)
            if item:
                items.append(item)
            continue
        if ref.startswith("mileage/"):
            trip = billing.load_mileage(root, Path(ref).stem)
            if trip:
                trips.append(trip)
            continue
        name, _, line_no = ref.rpartition(":")
        if not name.lower().endswith(".md"):
            continue
        person = Path(name).stem
        path = root / f"{person}.md"
        if not path.exists():
            continue
        lines = path.read_text(encoding="utf-8-sig").splitlines()
        try:
            n = int(line_no)
            raw = lines[n - 1]
        except (ValueError, IndexError):
            continue
        e, _ = parse_line(raw, path.name, n, person)
        if e:
            hours.append({"user": person, "job": e.job, "hours": (e.minutes() or 0) / 60,
                          "description": e.description, "ref": e.ref})
    return hours, items, trips


def create_bill(root: Path, refs: list[str], client_id: str | None = None,
                issued: date | None = None, terms: str | None = None,
                notes: str = "") -> str:
    """Create a draft from selected pending entries and/or items."""
    billing.ensure_dirs(root)
    clients = []
    p = root / "clients"
    if p.exists():
        for f in sorted(p.glob("*.md")):
            c = billing.load_client(root, f.stem)
            if c:
                clients.append(c)
    hours, items, trips = _entries_from_refs(root, refs)
    mapped_hours = [(billing.client_for_job(h["job"], clients), h) for h in hours]
    mapped_items, mapped_trips = [], []
    for i in items + trips:
        c = next((c for c in clients if c["id"] == i.get("client")), None) or \
            billing.client_for_job(i.get("job", ""), clients)
        (mapped_items if "vendor" in i else mapped_trips).append((c, i))
    mapped = mapped_hours + mapped_items + mapped_trips
    client_ids = {c["id"] for c, _ in mapped if c}
    if not client_ids:
        raise WriteError("no client matches the selected entries; define a client with job prefixes")
    if client_id and client_ids - {client_id}:
        raise WriteError("selected entries belong to more than one client")
    if not client_id:
        if len(client_ids) > 1:
            raise WriteError("selected entries span multiple clients; pick one client")
        client_id = client_ids.pop()
    client = next((c for c in clients if c["id"] == client_id), None)
    if client is None:
        raise WriteError(f"no such client: {client_id}")

    from .config import load as load_config
    cfg = load_config(root)
    issued = issued or date.today()
    number = billing.next_number(root, cfg)
    terms = terms or client.get("terms") or "net30"
    grouped: dict[str, dict] = {}
    for c, h in mapped_hours:
        if c and c["id"] == client_id:
            rate = billing.rate_for(c, h["job"])
            g = grouped.setdefault(h["job"], {"kind": "hours", "job": h["job"], "description": "",
                                              "hours": 0.0, "rate": rate, "show": rate != 0})
            g["hours"] = round(g["hours"] + h["hours"], 4)
    lines = [dict(v, amount=billing.line_amount(v)) for v in grouped.values()]
    for c, i in mapped_items:
        if c and c["id"] == client_id:
            lines.append(billing.item_line(i, client, cfg.get("default_markup", 0)))
    for c, t in mapped_trips:
        if c and c["id"] == client_id:
            lines.append(billing.mileage_line(t, client, issued.year))
    bill = {
        "number": number, "client": client_id, "status": "draft",
        "issued": str(issued), "due": str(billing.due_date(issued, terms)), "terms": terms,
        "client_snapshot": {k: client.get(k, "") for k in ("name", "address", "contact", "email", "phone")},
        "sender_snapshot": cfg.business(),
        "entries": [h["ref"] for c, h in mapped_hours if c and c["id"] == client_id],
        "items": [i["ref"] for c, i in mapped_items if c and c["id"] == client_id],
        "mileage": [t["ref"] for c, t in mapped_trips if c and c["id"] == client_id],
        "lines": lines, "payments": [], "notes": notes or "",
    }
    billing.save_bill(root, number, bill, notes)
    return number


def create_fixed_bid(root: Path, client_id: str, job: str, description: str,
                     total: float, deposit: float = 0.0, issued: date | None = None,
                     terms: str | None = None, notes: str = "") -> str:
    """A draft bill for a fixed-bid project: one price line, $0 hours attached."""
    from .config import load as load_config
    from .parse import parse_text
    from .paths import users as person_names

    billing.ensure_dirs(root)
    client = billing.load_client(root, client_id)
    if client is None:
        raise WriteError(f"no such client: {client_id}")
    job = str(job or "").strip()
    if not job:
        raise WriteError("a fixed bid needs a job code")
    cfg = load_config(root)
    issued = issued or date.today()
    terms = terms or client.get("terms") or cfg.get("default_terms", "net30") or "net30"
    number = billing.next_number(root, cfg)

    attached = []
    for name in person_names(root):
        path = root / f"{name}.md"
        entries, _ = parse_text(path.read_text(encoding="utf-8-sig"), path.name, name)
        attached.extend(e for e in entries
                        if e.status == "pending" and
                        (e.job == job or e.job.startswith(job + "/")))
    grouped: dict[str, dict] = {}
    for e in attached:
        g = grouped.setdefault(e.job, {"kind": "hours", "job": e.job, "description": "",
                                       "hours": 0.0, "rate": 0.0, "show": False})
        g["hours"] = round(g["hours"] + ((e.minutes() or 0) / 60), 4)
    lines = [dict(line, amount=billing.line_amount(line)) for line in grouped.values()]
    price = round(float(total), 2)
    lines.append({"kind": "item", "job": job, "description": description or "Fixed bid",
                  "qty": 1.0, "unit_price": price, "markup": 0, "amount": price, "show": True})

    payments = []
    if deposit:
        payments.append({"date": str(issued), "amount": round(float(deposit), 2),
                         "method": "deposit", "note": "Deposit"})
    bill = {
        "number": number, "client": client_id, "status": "draft", "project": job,
        "issued": str(issued), "due": str(billing.due_date(issued, terms)), "terms": terms,
        "client_snapshot": {k: client.get(k, "")
                            for k in ("name", "address", "contact", "email", "phone")},
        "sender_snapshot": cfg.business(),
        "entries": [e.ref for e in attached], "items": [], "lines": lines,
        "payments": payments, "notes": notes or "",
    }
    billing.save_bill(root, number, bill, notes)
    return number


def _set_hour_bill(root: Path, ref: str, number: str = "") -> None:
    """Write the billed status and bill id into the person's .md line."""
    name, _, n = str(ref).rpartition(":")
    if not name.lower().endswith(".md"):
        return
    person = Path(name).stem
    path = root / f"{person}.md"
    if not path.exists():
        return
    lines = read_lines(path)
    try:
        i = int(n) - 1
        e, _ = parse_line(lines[i], path.name, i + 1, person)
    except (ValueError, IndexError):
        return
    if e is None:
        return
    lines[i] = format_line(e.day, e.start.time().replace(second=0, microsecond=0),
                           e.end.time().replace(second=0, microsecond=0) if e.end else None,
                           e.job, e.description, "billed" if number else "pending", number)
    write_lines(path, lines)


def _set_item_bill(root: Path, ref: str, number: str = "") -> None:
    stem = Path(str(ref)).stem
    item = billing.load_item(root, stem)
    if item is None:
        return
    fields = {k: v for k, v in item.items() if k not in ("id", "body", "ref", "bill_by")}
    fields["status"] = "billed" if number else "pending"
    fields["bill"] = number
    billing.save_item(root, stem, fields, item.get("body", ""))


def _set_trip_bill(root: Path, ref: str, number: str = "") -> None:
    name = Path(str(ref)).stem
    trip = billing.load_mileage(root, name)
    if trip is None:
        return
    fields = {k: v for k, v in trip.items()
              if k not in ("id", "body", "ref", "miles", "amount")}
    fields["status"] = "billed" if number else "pending"
    fields["bill"] = number
    billing.save_mileage(root, name, fields, trip.get("body", ""))


def save_bill(root: Path, number: str, fields: dict, body: str = "") -> None:
    bill = billing.load_bill(root, number)
    if bill is None:
        raise WriteError(f"no such bill: {number}")
    if bill.get("status") in ("sent", "paid", "void"):
        raise WriteError("a sent bill is frozen; void it first")
    merged = {k: v for k, v in bill.items() if k not in ("body",)}
    merged.update(fields)
    merged["lines"] = [dict(l, amount=billing.line_amount(l)) for l in (merged.get("lines") or [])]
    billing.save_bill(root, number, merged, body)


def send_bill(root: Path, number: str) -> None:
    bill = billing.load_bill(root, number)
    if bill is None:
        raise WriteError(f"no such bill: {number}")
    if bill.get("status") != "draft":
        raise WriteError("only a draft can be sent")
    issued = billing.as_date(bill.get("issued")) or date.today()
    bill["issued"] = str(issued)
    bill["due"] = str(billing.due_date(issued, bill.get("terms")))
    bill["status"] = "sent"
    billing.save_bill(root, number, bill, bill.get("body", ""))
    for ref in bill.get("entries") or []:
        _set_hour_bill(root, ref, number)
    for ref in bill.get("items") or []:
        _set_item_bill(root, ref, number)
    for ref in bill.get("mileage") or []:
        _set_trip_bill(root, ref, number)


def delete_bill(root: Path, number: str) -> None:
    bill = billing.load_bill(root, number)
    if bill is None:
        raise WriteError(f"no such bill: {number}")
    if bill.get("status") != "draft":
        raise WriteError("only a draft bill can be deleted")
    path = root / "bills" / f"{number}.md"
    path.unlink()


def void_bill(root: Path, number: str) -> None:
    bill = billing.load_bill(root, number)
    if bill is None:
        raise WriteError(f"no such bill: {number}")
    bill["status"] = "void"
    billing.save_bill(root, number, bill, bill.get("body", ""))
    for ref in bill.get("entries") or []:
        _set_hour_bill(root, ref)
    for ref in bill.get("items") or []:
        _set_item_bill(root, ref)
    for ref in bill.get("mileage") or []:
        _set_trip_bill(root, ref)


def add_payment(root: Path, number: str, paid_on: str, amount: float,
                method: str = "", note: str = "") -> None:
    bill = billing.load_bill(root, number)
    if bill is None:
        raise WriteError(f"no such bill: {number}")
    if bill.get("status") not in ("sent", "paid"):
        raise WriteError("only a sent bill can take payments")
    payments = list(bill.get("payments") or [])
    payments.append({"date": paid_on or str(date.today()), "amount": round(float(amount), 2),
                     "method": method, "note": note})
    bill["payments"] = payments
    totals = billing.bill_totals(bill)
    if totals["balance"] <= 0:
        bill["status"] = "paid"
    billing.save_bill(root, number, bill, bill.get("body", ""))
