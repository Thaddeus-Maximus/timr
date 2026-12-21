"""The canonical SQLite database. Markdown files are export snapshots only."""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

SCHEMA = 1
DB_NAME = "timr.sqlite"

DDL = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS people (id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS clients (
  id TEXT PRIMARY KEY, name TEXT, address TEXT, contact TEXT, email TEXT, phone TEXT,
  terms TEXT, rate REAL, markup REAL, prefixes TEXT, mileage_rate REAL, mileage_rates TEXT,
  rates TEXT);
CREATE TABLE IF NOT EXISTS entries (
  id INTEGER PRIMARY KEY AUTOINCREMENT, user TEXT, job TEXT, description TEXT,
  start TEXT, end TEXT, status TEXT, billed_by TEXT);
CREATE TABLE IF NOT EXISTS items (
  id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, description TEXT, vendor TEXT,
  client TEXT, job TEXT, amount REAL, markup REAL, status TEXT, receipt TEXT, bill TEXT);
CREATE TABLE IF NOT EXISTS mileage (
  id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, vehicle TEXT, start_miles REAL,
  end_miles REAL, miles REAL, start_time TEXT, end_date TEXT, end_time TEXT, client TEXT,
  description TEXT, rate REAL, amount REAL, status TEXT, bill TEXT);
CREATE TABLE IF NOT EXISTS bills (
  number TEXT PRIMARY KEY, client TEXT, project TEXT, status TEXT, issued TEXT, due TEXT,
  terms TEXT, client_snapshot TEXT, sender_snapshot TEXT, notes TEXT);
CREATE TABLE IF NOT EXISTS bill_entries (number TEXT, entry_id INTEGER);
CREATE TABLE IF NOT EXISTS bill_items (number TEXT, item_id INTEGER);
CREATE TABLE IF NOT EXISTS bill_mileage (number TEXT, trip_id INTEGER);
CREATE TABLE IF NOT EXISTS bill_lines (
  number TEXT, ord INTEGER, kind TEXT, job TEXT, description TEXT, hours REAL, rate REAL,
  qty REAL, unit_price REAL, markup REAL, miles REAL, amount REAL, show INTEGER);
CREATE TABLE IF NOT EXISTS payments (
  number TEXT, ord INTEGER, date TEXT, amount REAL, method TEXT, note TEXT);
CREATE INDEX IF NOT EXISTS entries_user ON entries(user);
CREATE INDEX IF NOT EXISTS entries_start ON entries(start);
CREATE INDEX IF NOT EXISTS items_status ON items(status);
CREATE INDEX IF NOT EXISTS mileage_status ON mileage(status);
CREATE INDEX IF NOT EXISTS bills_status ON bills(status);
"""


class Database:
    def __init__(self, root: Path):
        self.root = root
        self.path = root / DB_NAME
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self.lock:
            self.db.executescript(DDL)
            cols = {r[1] for r in self.db.execute("PRAGMA table_info(clients)")}
            if "rates" not in cols:
                self.db.execute("ALTER TABLE clients ADD COLUMN rates TEXT")
            mcols = {r[1] for r in self.db.execute("PRAGMA table_info(mileage)")}
            if "end_date" not in mcols:
                self.db.execute("ALTER TABLE mileage ADD COLUMN end_date TEXT")
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('schema', ?)", (str(SCHEMA),))
            self.db.commit()

    def q(self, sql: str, *args):
        with self.lock:
            return self.db.execute(sql, args).fetchall()

    def q1(self, sql: str, *args):
        with self.lock:
            row = self.db.execute(sql, args).fetchone()
        return row[0] if row is not None else None

    def execute(self, sql: str, *args) -> sqlite3.Cursor:
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur

    def lastrowid(self, sql: str, *args) -> int:
        with self.lock:
            cur = self.db.execute(sql, args)
            rowid = cur.lastrowid
            self.db.commit()
        return rowid
