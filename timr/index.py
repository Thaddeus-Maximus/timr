"""The SQLite index: derived, disposable, rebuilt from the people's files (spec §5)."""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from . import billing, config as config_mod, frontmatter
from .model import Warning
from .parse import parse_text
from .paths import rel, state_dir, users

SCHEMA = 6
TS = "%Y-%m-%dT%H:%M"

DDL = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE files (path TEXT PRIMARY KEY, user TEXT, mtime REAL, size INTEGER);
CREATE TABLE entries (
  user TEXT, path TEXT, line INTEGER, day TEXT, start TEXT, end TEXT, job TEXT,
  description TEXT, status TEXT, minutes REAL, open INTEGER, raw TEXT, billed_by TEXT,
  PRIMARY KEY (user, line));
CREATE TABLE warnings (path TEXT, line INTEGER, code TEXT, severity TEXT, message TEXT);
CREATE INDEX entries_job ON entries(job);
CREATE INDEX entries_day ON entries(day);
CREATE INDEX entries_status ON entries(status);
CREATE INDEX entries_user ON entries(user);
CREATE TABLE clients (id TEXT PRIMARY KEY, name TEXT, address TEXT, contact TEXT, email TEXT,
  phone TEXT, terms TEXT, rate REAL, markup REAL, prefixes TEXT, path TEXT);
CREATE TABLE items (id TEXT PRIMARY KEY, date TEXT, description TEXT, vendor TEXT, client TEXT,
  job TEXT, amount REAL, markup REAL, status TEXT, receipt TEXT, bill TEXT, path TEXT);
CREATE TABLE bills (number TEXT PRIMARY KEY, client TEXT, project TEXT, status TEXT, issued TEXT,
  due TEXT, terms TEXT, subtotal REAL, paid REAL, balance REAL, path TEXT,
  client_snapshot TEXT, sender_snapshot TEXT);
CREATE TABLE bill_entries (number TEXT, ref TEXT);
CREATE TABLE bill_items (number TEXT, ref TEXT);
CREATE TABLE bill_mileage (number TEXT, ref TEXT);
CREATE TABLE mileage (id TEXT PRIMARY KEY, date TEXT, vehicle TEXT, start_miles REAL,
  end_miles REAL, miles REAL, start_time TEXT, end_time TEXT, client TEXT, description TEXT,
  rate REAL, amount REAL, status TEXT, bill TEXT, path TEXT);
CREATE TABLE bill_lines (number TEXT, ord INTEGER, kind TEXT, job TEXT, description TEXT,
  hours REAL, rate REAL, qty REAL, unit_price REAL, markup REAL, miles REAL, amount REAL,
  show INTEGER);
CREATE TABLE payments (number TEXT, ord INTEGER, date TEXT, amount REAL, method TEXT, note TEXT);
"""


def ts(dt) -> str | None:
    return dt.strftime(TS) if dt else None


class Index:
    def __init__(self, root: Path, db_path: Path | None = None):
        self.root = root
        self.db_path = db_path or state_dir(root) / "index.sqlite"
        self.lock = threading.RLock()
        self.config = None
        self._config_mtime = None
        self.cache: dict[str, tuple] = {}
        self.clients_cache: dict[str, tuple] = {}
        self.items_cache: dict[str, tuple] = {}
        self.mileage_cache: dict[str, tuple] = {}
        self.bills_cache: dict[str, tuple] = {}
        self.generation = 0
        self.db = self._open()

    def _open(self) -> sqlite3.Connection:
        if self.db_path.exists():
            try:
                db = sqlite3.connect(self.db_path, check_same_thread=False)
                v = db.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
                if v and int(v[0]) == SCHEMA:
                    db.row_factory = sqlite3.Row
                    return db
                db.close()
            except sqlite3.DatabaseError:
                pass
            try:
                self.db_path.unlink()
            except PermissionError:
                db = sqlite3.connect(self.db_path, check_same_thread=False)
                for n in ("entries", "warnings", "files", "meta"):
                    db.execute(f'DROP TABLE IF EXISTS "{n}"')
                db.commit()
                db.close()
        db = sqlite3.connect(self.db_path, check_same_thread=False)
        db.executescript(DDL)
        db.execute("INSERT INTO meta VALUES ('schema', ?)", (str(SCHEMA),))
        db.commit()
        db.row_factory = sqlite3.Row
        return db

    def q(self, sql: str, *args):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def q1(self, sql: str, *args):
        with self.lock:
            row = self.db.execute(sql, args).fetchone()
        return row[0] if row is not None else None

    def refresh(self, force: bool = False) -> bool:
        """Re-parse changed files and rebuild if anything changed. → changed?"""
        with self.lock:
            cpath = self.root / config_mod.CONFIG_NAME
            cm = cpath.stat().st_mtime if cpath.exists() else None
            if self.config is None or cm != self._config_mtime:
                self.config = config_mod.load(self.root)
                self._config_mtime = cm
                force = True
            seen = set()
            changed = force
            for name in users(self.root):
                p = self.root / f"{name}.md"
                r = rel(self.root, p)
                seen.add(r)
                try:
                    s = p.stat()
                    key = (s.st_mtime, s.st_size)
                    text = p.read_text(encoding="utf-8-sig")
                except (OSError, UnicodeDecodeError):
                    key, text = None, ""
                c = self.cache.get(r)
                if c and c[0] == key:
                    continue
                entries, warnings = parse_text(text, r, name)
                self.cache[r] = (key, entries, warnings)
                changed = True
            for gone in set(self.cache) - seen:
                del self.cache[gone]
                changed = True
            for folder, cache in (("clients", self.clients_cache),
                                  ("items", self.items_cache),
                                  ("mileage", self.mileage_cache),
                                  ("bills", self.bills_cache)):
                if self._scan_dir(folder, cache):
                    changed = True
            if changed:
                self._rebuild()
                self.generation += 1
            return changed

    def _scan_dir(self, folder: str, cache: dict) -> bool:
        """Re-parse changed .md files in a billing folder. → changed?"""
        changed = False
        seen = set()
        base = self.root / folder
        if base.exists():
            for p in sorted(base.glob("*.md")):
                r = rel(self.root, p)
                seen.add(r)
                try:
                    s = p.stat()
                    key = (s.st_mtime, s.st_size)
                    text = p.read_text(encoding="utf-8-sig")
                except (OSError, UnicodeDecodeError):
                    key, text = None, ""
                c = cache.get(r)
                if c and c[0] == key:
                    continue
                fields, _, _ = frontmatter.load(text)
                fields["id"] = p.stem
                cache[r] = (key, fields)
                changed = True
        for gone in set(cache) - seen:
            del cache[gone]
            changed = True
        return changed

    def _rebuild(self) -> None:
        def num(v):
            try:
                return float(v)
            except (TypeError, ValueError):
                return 0.0

        with self.lock:
            rows, warns, files = [], [], []
            billed_by: dict[str, str] = {}
            for path, (_, bill) in sorted(self.bills_cache.items()):
                number = bill.get("number") or Path(path).stem
                if bill.get("status") in ("sent", "paid"):
                    for ref in ((bill.get("entries") or []) + (bill.get("items") or []) +
                                (bill.get("mileage") or [])):
                        billed_by[str(ref)] = number
            for path, (key, entries, warnings) in sorted(self.cache.items()):
                for e in entries:
                    bill = e.bill or billed_by.get(e.ref, "")
                    status = "billed" if bill else e.status
                    rows.append((e.user, path, e.line, e.day.isoformat(), ts(e.start), ts(e.end),
                                 e.job, e.description, status, e.minutes(), int(e.open), e.raw,
                                 bill))
                warns.extend((path, w.line, w.code, w.severity, w.message) for w in warnings)
                if key is not None:
                    files.append((path, path[:-3], key[0], key[1]))

            clients = []
            for path, (_, c) in sorted(self.clients_cache.items()):
                clients.append((c.get("id", ""), c.get("name", ""), c.get("address", ""),
                                c.get("contact", ""), c.get("email", ""), c.get("phone", ""),
                                c.get("terms", ""), num(c.get("rate")), num(c.get("markup")),
                                json.dumps(c.get("prefixes") or []), path))
            items = []
            for path, (_, i) in sorted(self.items_cache.items()):
                ident = i.get("id", "")
                bill = i.get("bill") or billed_by.get(f"items/{ident}.md", "")
                items.append((ident, str(i.get("date") or ""), i.get("description", ""),
                              i.get("vendor", ""), i.get("client", ""), i.get("job", ""),
                              num(i.get("amount")), num(i.get("markup")),
                              "billed" if bill else i.get("status", "pending"),
                              i.get("receipt", ""), bill, path))

            mileage = []
            for path, (_, trip) in sorted(self.mileage_cache.items()):
                ident = trip.get("id", "")
                miles, amount = billing.mileage_numbers(trip)
                bill = trip.get("bill") or billed_by.get(f"mileage/{ident}.md", "")
                mileage.append((ident, str(trip.get("date") or ""), trip.get("vehicle", ""),
                                num(trip.get("start_miles")), num(trip.get("end_miles")),
                                miles, str(trip.get("start_time") or ""),
                                str(trip.get("end_time") or ""), trip.get("client", ""),
                                trip.get("description", ""),
                                num(trip.get("rate")) if trip.get("rate") not in (None, "") else 0.0,
                                amount, "billed" if bill else trip.get("status", "pending"),
                                bill, path))

            bills, bill_entries, bill_items, bill_mileage, lines, payments = [], [], [], [], [], []
            for path, (_, b) in sorted(self.bills_cache.items()):
                number = b.get("number") or Path(path).stem
                totals = billing.bill_totals(b)
                bills.append((number, b.get("client", ""), b.get("project", ""),
                              b.get("status", "draft"),
                              str(b.get("issued") or ""), str(b.get("due") or ""),
                              b.get("terms", ""), totals["subtotal"], totals["paid"],
                              totals["balance"], path,
                              json.dumps(b.get("client_snapshot") or {}),
                              json.dumps(b.get("sender_snapshot") or {})))
                bill_entries.extend((number, str(r)) for r in (b.get("entries") or []))
                bill_items.extend((number, str(r)) for r in (b.get("items") or []))
                bill_mileage.extend((number, str(r)) for r in (b.get("mileage") or []))
                for n, line in enumerate(b.get("lines") or [], 1):
                    lines.append((number, n, line.get("kind", "item"), line.get("job", ""),
                                  line.get("description", ""), num(line.get("hours")),
                                  num(line.get("rate")), num(line.get("qty")),
                                  num(line.get("unit_price")), num(line.get("markup")),
                                  num(line.get("miles")), num(line.get("amount")),
                                  int(bool(line.get("show", 1)))))
                for n, pay in enumerate(b.get("payments") or [], 1):
                    payments.append((number, n, str(pay.get("date") or ""), num(pay.get("amount")),
                                     pay.get("method", ""), pay.get("note", "")))

            # One immediate transaction: another process refreshing the same
            # SQLite file at the same time can't interleave DELETE and INSERT.
            # INSERT OR REPLACE keeps a stale cache row from crashing a refresh.
            self.db.execute("BEGIN IMMEDIATE")
            try:
                for table in ("entries", "warnings", "files", "clients", "items", "mileage",
                              "bills", "bill_entries", "bill_items", "bill_mileage",
                              "bill_lines", "payments"):
                    self.db.execute(f"DELETE FROM {table}")
                self.db.executemany(
                    "INSERT OR REPLACE INTO entries (user, path, line, day, start, end, job, "
                    "description, status, minutes, open, raw, billed_by) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
                self.db.executemany(
                    "INSERT OR REPLACE INTO warnings (path, line, code, severity, message) "
                    "VALUES (?,?,?,?,?)", warns)
                self.db.executemany("INSERT OR REPLACE INTO files VALUES (?,?,?,?)", files)
                self.db.executemany("INSERT OR REPLACE INTO clients VALUES (?,?,?,?,?,?,?,?,?,?,?)", clients)
                self.db.executemany("INSERT OR REPLACE INTO items VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", items)
                self.db.executemany("INSERT OR REPLACE INTO mileage VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", mileage)
                self.db.executemany("INSERT OR REPLACE INTO bills VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", bills)
                self.db.executemany("INSERT OR REPLACE INTO bill_entries VALUES (?,?)", bill_entries)
                self.db.executemany("INSERT OR REPLACE INTO bill_items VALUES (?,?)", bill_items)
                self.db.executemany("INSERT OR REPLACE INTO bill_mileage VALUES (?,?)", bill_mileage)
                self.db.executemany("INSERT OR REPLACE INTO bill_lines VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", lines)
                self.db.executemany("INSERT OR REPLACE INTO payments VALUES (?,?,?,?,?,?)", payments)
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
