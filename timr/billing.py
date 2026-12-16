"""Clients, billable items and bills: files as truth, helpers for the UI (spec §7)."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from pathlib import Path

from . import config as config_mod, frontmatter
from .model import format_day, parse_day
from .paths import atomic_write

STATUS = ("pending", "billed", "ate")
KINDS = ("hours", "item", "mileage", "credit")


def _str(v) -> str:
    return "" if v is None else str(v)


def as_date(v) -> date | None:
    return parse_day(v)


def money(v) -> str:
    return f"${v:,.2f}"


def roots(root: Path) -> dict[str, Path]:
    return {name: root / name for name in ("clients", "items", "mileage", "bills")}


def ensure_dirs(root: Path) -> None:
    for p in roots(root).values():
        p.mkdir(exist_ok=True)


# --- clients -----------------------------------------------------------------
CLIENT_DEFAULTS = {"name": "", "address": "", "contact": "", "email": "", "phone": "",
                   "terms": "", "rate": 0.0, "markup": 0.0, "prefixes": [], "notes": "",
                   "mileage_rate": 0.0, "mileage_rates": {}}


def load_client(root: Path, name: str) -> dict | None:
    p = root / "clients" / f"{name}.md"
    if not p.exists():
        return None
    fields, split, _ = frontmatter.load(p.read_text(encoding="utf-8-sig"))
    out = dict(CLIENT_DEFAULTS)
    out.update(fields)
    out["id"] = name
    out["body"] = split.body.strip()
    return out


def save_client(root: Path, name: str, fields: dict, body: str = "") -> Path:
    ensure_dirs(root)
    p = root / "clients" / f"{name}.md"
    clean = {k: v for k, v in fields.items() if k not in ("id", "body", "prefixes") and v not in (None, "")}
    if fields.get("prefixes"):
        clean["prefixes"] = fields["prefixes"]
    atomic_write(p, frontmatter.dump(clean, (body or "").strip() + "\n" if body else ""))
    return p


def client_prefixes(client: dict) -> list[str]:
    raw = client.get("prefixes") or []
    if isinstance(raw, str):
        raw = [x.strip() for x in raw.split(",") if x.strip()]
    return [str(x) for x in raw] or [client.get("id", "")]


def client_for_job(job: str, clients: list[dict]) -> dict | None:
    matches = []
    for c in clients:
        for prefix in client_prefixes(c):
            if prefix and (job == prefix or job.startswith(prefix + "/") or
                           job.startswith(prefix + "-") or job.startswith(prefix + " ")):
                matches.append((len(prefix), c))
                break
    return max(matches, key=lambda x: x[0])[1] if matches else None


def rate_for(client: dict | None, job: str, fallback: float = 0.0) -> float:
    if not client:
        return fallback
    rates = client.get("rates") or {}
    keys = [k for k in rates if job == k or job.endswith("/" + str(k)) or job.endswith("-" + str(k))]
    if keys:
        try:
            return float(rates[max(keys, key=len)])
        except (TypeError, ValueError):
            pass
    try:
        return float(client.get("rate") or fallback)
    except (TypeError, ValueError):
        return fallback


def mileage_rate(client: dict | None, year: int | None = None) -> float:
    """Year-specific client rate, then client default, then zero."""
    if not client:
        return 0.0
    year = year or date.today().year
    rates = client.get("mileage_rates") or {}
    if isinstance(rates, dict):
        for key, value in rates.items():
            if str(key) == str(year):
                try:
                    return float(value)
                except (TypeError, ValueError):
                    break
    try:
        return float(client.get("mileage_rate") or 0)
    except (TypeError, ValueError):
        return 0.0


# --- items -------------------------------------------------------------------
ITEM_DEFAULTS = {"date": None, "description": "", "vendor": "", "client": "", "job": "",
                 "amount": 0.0, "markup": None, "status": "pending", "receipt": "", "bill": ""}


def load_item(root: Path, name: str) -> dict | None:
    p = root / "items" / f"{name}.md"
    if not p.exists():
        return None
    fields, split, _ = frontmatter.load(p.read_text(encoding="utf-8-sig"))
    out = dict(ITEM_DEFAULTS)
    out.update(fields)
    out["id"] = name
    out["body"] = split.body.strip()
    out["ref"] = f"items/{name}.md"
    return out


def save_item(root: Path, name: str, fields: dict, body: str = "") -> Path:
    ensure_dirs(root)
    p = root / "items" / f"{name}.md"
    clean = {k: v for k, v in fields.items() if k not in ("id", "body", "ref", "bill_by") and v not in (None, "")}
    if clean.get("date"):
        clean["date"] = format_day(clean["date"])
    atomic_write(p, frontmatter.dump(clean, (body or "").strip() + "\n" if body else ""))
    return p


def item_stem(date_value, description: str, existing: set[str]) -> str:
    day = as_date(date_value) or date.today()
    base = re.sub(r"[^a-z0-9]+", "-", (description or "item").lower()).strip("-")[:40] or "item"
    stem = f"{format_day(day)}-{base}"
    n = 2
    while stem in existing:
        stem = f"{format_day(day)}-{base}-{n}"
        n += 1
    return stem


def item_line(item: dict, client: dict | None, default_markup: float = 0.0) -> dict:
    try:
        amount = float(item.get("amount") or 0)
    except (TypeError, ValueError):
        amount = 0.0
    try:
        markup = float(item.get("markup")) if item.get("markup") not in (None, "") else \
            float((client or {}).get("markup") or default_markup or 0)
    except (TypeError, ValueError):
        markup = 0.0
    return {"kind": "item", "description": item.get("description", ""),
            "client": item.get("client", ""), "job": item.get("job", ""),
            "item": item.get("id", ""), "qty": 1.0, "unit_price": round(amount, 2),
            "markup": markup, "amount": round(amount * (1 + markup / 100), 2)}


# --- mileage -----------------------------------------------------------------
MILEAGE_DEFAULTS = {"date": None, "vehicle": "", "start_miles": 0.0, "end_miles": 0.0,
                    "start_time": "", "end_time": "", "client": "", "description": "",
                    "rate": None, "status": "pending", "bill": ""}


def load_mileage(root: Path, name: str) -> dict | None:
    p = root / "mileage" / f"{name}.md"
    if not p.exists():
        return None
    fields, split, _ = frontmatter.load(p.read_text(encoding="utf-8-sig"))
    out = dict(MILEAGE_DEFAULTS)
    out.update(fields)
    out["id"] = name
    out["body"] = split.body.strip()
    out["ref"] = f"mileage/{name}.md"
    return out


def save_mileage(root: Path, name: str, fields: dict, body: str = "") -> Path:
    ensure_dirs(root)   # need mileage folder too
    p = root / "mileage" / f"{name}.md"
    clean = {k: v for k, v in fields.items()
             if k not in ("id", "body", "ref", "miles", "amount", "bill_by") and v not in (None, "")}
    if clean.get("date"):
        clean["date"] = format_day(clean["date"])
    atomic_write(p, frontmatter.dump(clean, (body or "").strip() + "\n" if body else ""))
    return p


def mileage_numbers(item: dict) -> tuple[float, float]:
    try:
        miles = max(0.0, float(item.get("end_miles") or 0) - float(item.get("start_miles") or 0))
        rate = float(item.get("rate") or 0)
    except (TypeError, ValueError):
        return 0.0, 0.0
    return round(miles, 2), round(miles * rate, 2)


def mileage_stem(date_value, description: str, existing: set[str]) -> str:
    day = as_date(date_value) or date.today()
    base = re.sub(r"[^a-z0-9]+", "-", (description or "trip").lower()).strip("-")[:40] or "trip"
    stem = f"{format_day(day)}-{base}"
    n = 2
    while stem in existing:
        stem = f"{format_day(day)}-{base}-{n}"
        n += 1
    return stem


def mileage_line(trip: dict, client: dict | None, year: int | None = None) -> dict:
    miles, amount = mileage_numbers(trip)
    if trip.get("rate") in (None, ""):
        rate = mileage_rate(client, year)
        amount = round(miles * rate, 2)
    else:
        try:
            rate = float(trip.get("rate"))
        except (TypeError, ValueError):
            rate = 0.0
    return {"kind": "mileage", "job": trip.get("client", ""),
            "description": f"{trip.get('vehicle', '')} - {trip.get('description', '')}".strip(" -"),
            "miles": miles, "rate": rate, "amount": amount, "vehicle": trip.get("vehicle", "")}


# --- bills -------------------------------------------------------------------
def terms_days(terms) -> int:
    if isinstance(terms, int):
        return terms
    s = str(terms or "").strip().lower().replace(" ", "")
    if s in ("receipt", "dueonreceipt", "onreceipt", "0"):
        return 0
    m = re.fullmatch(r"net(\d+)", s)
    if m:
        return int(m.group(1))
    m = re.fullmatch(r"(\d+)", s)
    if m:
        return int(m.group(1))
    return 30


def due_date(issued: date | None, terms) -> date | None:
    return issued + timedelta(days=terms_days(terms)) if issued else None


_NUMBER_TOKEN = re.compile(r"\{(year|short_year|seq)(?::[^}]*)?\}")


def _number_regex(fmt: str):
    """Match existing bill stems back to their sequence number."""
    parts, pos, seen = [], 0, False
    for m in _NUMBER_TOKEN.finditer(fmt):
        parts.append(re.escape(fmt[pos:m.start()]))
        name = m.group(1)
        if name == "seq" and not seen:
            parts.append(r"(?P<seq>\d+)")
            seen = True
        elif name == "seq":
            parts.append(r"\d+")
        elif name == "year":
            parts.append(r"\d{4}")
        else:
            parts.append(r"\d{2}")
        pos = m.end()
    parts.append(re.escape(fmt[pos:]))
    return re.compile("^" + "".join(parts) + "$") if seen else None


def next_number(root: Path, config=None) -> str:
    """Allocate from the configured format; the sequence spans all bills."""
    cfg = config or config_mod.load(root)
    fmt = cfg.invoice_format
    n = cfg.invoice_start()
    rx = _number_regex(fmt)
    folder = root / "bills"
    if rx and folder.exists():
        for p in folder.glob("*.md"):
            m = rx.match(p.stem)
            if m:
                n = max(n, int(m.group("seq")) + 1)
    today = date.today()
    return fmt.format(year=today.year, short_year=today.strftime("%y"), seq=n)


def load_bill(root: Path, number: str) -> dict | None:
    p = root / "bills" / f"{number}.md"
    if not p.exists():
        return None
    fields, split, _ = frontmatter.load(p.read_text(encoding="utf-8-sig"))
    fields["number"] = number
    fields["body"] = split.body.strip()
    return fields


def save_bill(root: Path, number: str, fields: dict, body: str = "") -> Path:
    ensure_dirs(root)
    p = root / "bills" / f"{number}.md"
    clean = {k: v for k, v in fields.items() if k not in ("number", "body") and v not in (None, "")}
    for key in ("issued", "due"):
        if clean.get(key):
            clean[key] = format_day(clean[key])
    for pay in clean.get("payments") or []:
        if pay.get("date"):
            pay["date"] = format_day(pay["date"])
    atomic_write(p, frontmatter.dump(clean, (body or "").strip() + "\n" if body else ""))
    return p


def line_amount(line: dict) -> float:
    try:
        kind = line.get("kind", "item")
        if kind == "hours":
            return round(float(line.get("hours") or 0) * float(line.get("rate") or 0), 2)
        if kind == "mileage":
            base = float(line.get("miles") or 0) * float(line.get("rate") or 0)
            return round(base * (1 + float(line.get("markup") or 0) / 100), 2)
        if kind == "credit":
            return -abs(float(line.get("amount") or 0))
        return round(float(line.get("amount") or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def is_visible(line: dict) -> bool:
    """Hidden lines don't appear on the invoice and don't count toward it."""
    return line.get("show", 1) not in (False, 0, "0", "")


def bill_totals(bill: dict) -> dict:
    lines = [l for l in (bill.get("lines") or []) if is_visible(l)]
    subtotal = round(sum(line_amount(l) for l in lines), 2)
    paid = 0.0
    for p in bill.get("payments") or []:
        try:
            paid += float(p.get("amount") or 0)
        except (TypeError, ValueError):
            pass
    paid = round(paid, 2)
    return {"subtotal": subtotal, "paid": paid, "balance": round(subtotal - paid, 2)}
