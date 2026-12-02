"""The SQLite index: derived, disposable, rebuilt from the people's files (spec §5)."""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from . import config as config_mod
from .model import Warning
from .parse import parse_text
from .paths import rel, state_dir, users

SCHEMA = 2
TS = "%Y-%m-%dT%H:%M"

DDL = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE files (path TEXT PRIMARY KEY, user TEXT, mtime REAL, size INTEGER);
CREATE TABLE entries (
  user TEXT, path TEXT, line INTEGER, day TEXT, start TEXT, end TEXT, job TEXT,
  description TEXT, status TEXT, minutes REAL, open INTEGER, raw TEXT,
  PRIMARY KEY (user, line));
CREATE TABLE warnings (path TEXT, line INTEGER, code TEXT, severity TEXT, message TEXT);
CREATE INDEX entries_job ON entries(job);
CREATE INDEX entries_day ON entries(day);
CREATE INDEX entries_status ON entries(status);
CREATE INDEX entries_user ON entries(user);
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
            if changed:
                self._rebuild()
                self.generation += 1
            return changed

    def _rebuild(self) -> None:
        with self.lock:
            rows, warns, files = [], [], []
            for path, (key, entries, warnings) in sorted(self.cache.items()):
                for e in entries:
                    rows.append((e.user, path, e.line, e.day.isoformat(), ts(e.start), ts(e.end),
                                 e.job, e.description, e.status, e.minutes(), int(e.open), e.raw))
                warns.extend((path, w.line, w.code, w.severity, w.message) for w in warnings)
                if key is not None:
                    files.append((path, path[:-3], key[0], key[1]))
            # One immediate transaction: another process refreshing the same
            # SQLite file at the same time can't interleave DELETE and INSERT.
            # INSERT OR REPLACE keeps a stale cache row from crashing a refresh.
            self.db.execute("BEGIN IMMEDIATE")
            try:
                self.db.execute("DELETE FROM entries")
                self.db.execute("DELETE FROM warnings")
                self.db.execute("DELETE FROM files")
                self.db.executemany(
                    "INSERT OR REPLACE INTO entries (user, path, line, day, start, end, job, "
                    "description, status, minutes, open, raw) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
                self.db.executemany(
                    "INSERT OR REPLACE INTO warnings (path, line, code, severity, message) "
                    "VALUES (?,?,?,?,?)", warns)
                self.db.executemany("INSERT OR REPLACE INTO files VALUES (?,?,?,?)", files)
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
