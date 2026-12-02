"""Read-side façade: the web UI and CLI ask ``Timer``, never SQLite directly."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from . import config as config_mod
from .index import Index
from .model import duration_text, round_minutes
from .paths import user_path, users as file_users


class Timer:
    def __init__(self, root: Path, user: str | None = None):
        self.root = root
        self.user = user
        self.index = Index(root)
        self.index.refresh()

    def for_user(self, user: str) -> "Timer":
        """A view of the same index, scoped to one person (no re-indexing)."""
        t = Timer.__new__(Timer)
        t.root, t.user, t.index = self.root, user, self.index
        return t

    def refresh(self) -> bool:
        return self.index.refresh()

    @property
    def config(self):
        return self.index.config or config_mod.load(self.root)

    @property
    def rounding(self) -> int:
        return self.config.rounding

    def q(self, sql: str, *args):
        return self.index.q(sql, *args)

    def q1(self, sql: str, *args):
        return self.index.q1(sql, *args)

    def _where(self, prefix: str = "") -> tuple[str, list]:
        if not self.user:
            return "", []
        return f" WHERE {prefix}user = ?", [self.user]

    def _row(self, r) -> dict:
        m = r["minutes"]
        rm = None if m is None else round_minutes(m, self.rounding)
        return {
            "user": r["user"], "path": r["path"], "line": r["line"],
            "ref": f"{r['path']}:{r['line']}",
            "day": r["day"], "start": r["start"], "end": r["end"],
            "job": r["job"], "description": r["description"], "status": r["status"],
            "minutes": m, "rounded": rm, "duration": duration_text(m, self.rounding),
            "open": bool(r["open"]), "raw": r["raw"],
        }

    def users(self) -> list[str]:
        return file_users(self.root)

    def entries(self, job: str | None = None, status: str | None = None,
                limit: int | None = None, newest: bool = False) -> list[dict]:
        where, args = self._where()
        sql = "SELECT * FROM entries" + where
        clauses = []
        if job:
            clauses.append("(job = ? OR job LIKE ?)")
            args += [job, job + "/%"]
        if status and status != "all":
            clauses.append("status = ?")
            args.append(status)
        if clauses:
            sql += (" AND " if where else " WHERE ") + " AND ".join(clauses)
        sql += " ORDER BY start " + ("DESC" if newest else "ASC")
        if limit:
            sql += " LIMIT ?"
            args.append(limit)
        return [self._row(r) for r in self.q(sql, *args)]

    def entry(self, ref: str) -> dict | None:
        name, _, n = str(ref).rpartition(":")
        user = Path(name).stem if name.endswith(".md") else self.user
        try:
            line = int(n)
        except ValueError:
            return None
        if not user:
            return None
        rows = self.q("SELECT * FROM entries WHERE user=? AND line=?", user, line)
        return self._row(rows[0]) if rows else None

    def open_entry(self) -> dict | None:
        if not self.user:
            return None
        rows = self.q("SELECT * FROM entries WHERE user=? AND open=1 ORDER BY line DESC LIMIT 1",
                      self.user)
        return self._row(rows[0]) if rows else None

    def recent(self, limit: int = 50) -> list[dict]:
        return self.entries(limit=limit, newest=True)

    def warnings(self, include_info: bool = False) -> list[dict]:
        if self.user:
            rows = self.q("SELECT path, line, code, severity, message FROM warnings "
                          "WHERE path=? ORDER BY line", f"{self.user}.md")
        else:
            rows = self.q("SELECT path, line, code, severity, message FROM warnings ORDER BY path, line")
        out = []
        for r in rows:
            if include_info or r["severity"] != "info":
                d = dict(r)
                d["ref"] = f"{d['path']}:{d['line']}"
                out.append(d)
        return out

    def summary(self) -> dict:
        where, args = self._where()
        rows = self.q("SELECT status, minutes FROM entries" + where, *args)
        out = {"entries": len(rows), "open": 0,
               "billed_count": 0, "ate_count": 0, "pending_count": 0,
               "minutes": 0.0, "billed_minutes": 0.0, "ate_minutes": 0.0,
               "pending_minutes": 0.0}
        for r in rows:
            status = r["status"]
            out[f"{status}_count"] += 1
            m = r["minutes"] or 0
            out["minutes"] += m
            out[f"{status}_minutes"] += m
            if r["minutes"] is None:
                out["open"] += 1
        if self.rounding:
            for k in ("minutes", "billed_minutes", "ate_minutes", "pending_minutes"):
                out[k] = round_minutes(out[k], self.rounding)
        out["total"] = duration_text(out["minutes"], 0)
        out["billed"] = duration_text(out["billed_minutes"], 0)
        out["ate"] = duration_text(out["ate_minutes"], 0)
        out["pending"] = duration_text(out["pending_minutes"], 0)
        return out

    def totals(self, status: str | None = None) -> list[dict]:
        """Hours per job code, with every parent in a nested code credited too."""
        where, args = self._where()
        sql = "SELECT job, minutes FROM entries" + where
        if status and status != "all":
            sql += (" AND " if where else " WHERE ") + "status = ?"
            args.append(status)
        sql += " AND minutes IS NOT NULL" if where else " WHERE minutes IS NOT NULL"
        acc: dict[str, list] = {}
        for r in self.q(sql, *args):
            parts = r["job"].split("/")
            for i in range(1, len(parts) + 1):
                code = "/".join(parts[:i])
                a = acc.setdefault(code, [0.0, 0])
                a[0] += r["minutes"]
                a[1] += 1
        out = []
        for code, (minutes, count) in acc.items():
            out.append({"job": code, "minutes": minutes,
                        "duration": duration_text(minutes, self.rounding), "count": count})
        return sorted(out, key=lambda x: x["job"])

    def by_day(self, status: str | None = None) -> list[dict]:
        where, args = self._where()
        sql = "SELECT day, minutes FROM entries" + where
        if status and status != "all":
            sql += (" AND " if where else " WHERE ") + "status = ?"
            args.append(status)
        sql += " AND minutes IS NOT NULL" if where else " WHERE minutes IS NOT NULL"
        acc: dict[str, list] = {}
        for r in self.q(sql, *args):
            a = acc.setdefault(r["day"], [0.0, 0])
            a[0] += r["minutes"]
            a[1] += 1
        return [{"day": d, "minutes": v[0], "count": v[1],
                 "duration": duration_text(v[0], self.rounding)}
                for d, v in sorted(acc.items())]

    def jobs(self) -> list[str]:
        """Every job code and parent seen so far, for autocomplete."""
        where, args = self._where()
        seen: set[str] = set()
        for r in self.q("SELECT job FROM entries" + where, *args):
            parts = r["job"].split("/")
            for i in range(1, len(parts) + 1):
                seen.add("/".join(parts[:i]))
        return sorted(seen)

    def source_exists(self) -> bool:
        try:
            return user_path(self.root, self.user or "").exists()
        except ValueError:
            return False

    def summary_text(self) -> str:
        s = self.summary()
        who = f"{self.user}: " if self.user else ""
        return (f"{who}{s['entries']} entries · {s['total']} total · "
                f"{s['billed']} billed · {s['ate']} ate · {s['pending']} pending" +
                (f" · {s['open']} running" if s["open"] else ""))
