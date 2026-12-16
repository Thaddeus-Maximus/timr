"""Read-side façade: the web UI and CLI ask ``Timer``, never SQLite directly."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from . import config as config_mod
from .index import Index
from .model import day_label, duration_text, round_minutes
from .paths import user_path, users as file_users

SORTS = {
    "ref": "line", "line": "line", "day": "day", "start": "start", "when": "start",
    "job": "job", "status": "status", "description": "description",
    "duration": "minutes", "time": "minutes",
}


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
            "open": bool(r["open"]), "raw": r["raw"], "billed_by": r["billed_by"],
            "label": day_label(r["day"], r["start"][11:] if r["start"] else None),
        }

    def users(self) -> list[str]:
        return file_users(self.root)

    def entries(self, job: str | None = None, status: str | None = None,
                limit: int | None = None, newest: bool = False, q: str = "",
                sort: str = "start", desc: bool = False) -> list[dict]:
        where, args = self._where()
        sql = "SELECT * FROM entries" + where
        clauses = []
        if job:
            clauses.append("(job = ? OR job LIKE ?)")
            args += [job, job + "/%"]
        if status and status != "all":
            clauses.append("status = ?")
            args.append(status)
        if q:
            like = f"%{q.strip()}%"
            clauses.append("(job LIKE ? OR description LIKE ?)")
            args += [like, like]
        if clauses:
            sql += (" AND " if where else " WHERE ") + " AND ".join(clauses)
        column = SORTS.get(sort, "start")
        direction = "DESC" if desc or newest else "ASC"
        sql += f" ORDER BY {column} {direction}, start ASC"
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
        return [{"day": d, "label": day_label(d), "minutes": v[0], "count": v[1],
                 "duration": duration_text(v[0], self.rounding)}
                for d, v in sorted(acc.items())]

    def jobs(self) -> list[str]:
        """Job codes and parents, most recently used first, for autocomplete."""
        where, args = self._where()
        seen: dict[str, str] = {}
        for r in self.q("SELECT job, start FROM entries" + where, *args):
            parts = r["job"].split("/")
            for i in range(1, len(parts) + 1):
                code = "/".join(parts[:i])
                seen[code] = max(seen.get(code, ""), r["start"] or "")
        return [code for code, _ in sorted(seen.items(),
                                          key=lambda kv: (kv[1], kv[0]), reverse=True)]

    def source_exists(self) -> bool:
        try:
            return user_path(self.root, self.user or "").exists()
        except ValueError:
            return False

    def activity(self, weeks: int = 52) -> list[list[dict]]:
        """Hours per day; each day's hue is the weighted blend of its job colors."""
        import math

        def rgb(value, default=(61, 46, 23)):
            m = re.fullmatch(r"#([0-9a-fA-F]{6})", str(value or ""))
            if not m:
                return default
            h = m.group(1)
            return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

        where, args = self._where()
        mix: dict[str, list] = {}
        sql = "SELECT day, job, minutes FROM entries WHERE minutes IS NOT NULL"
        if where:
            sql += " AND user = ?"
        for r in self.q(sql, *args):
            hours = (r["minutes"] or 0) / 60
            color = rgb(self.config.job_color(r["job"]))
            entry = mix.setdefault(r["day"], [0.0, [0.0, 0.0, 0.0], {}])
            entry[0] += hours
            for i in range(3):
                entry[1][i] += color[i] * hours
            entry[2][r["job"]] = entry[2].get(r["job"], 0.0) + hours

        today = date.today()
        start = today - timedelta(days=today.weekday() + (weeks - 1) * 7)
        grid = []
        for w in range(weeks):
            column = []
            for d in range(7):
                day = start + timedelta(weeks=w, days=d)
                total, sums, jobs = mix.get(day.isoformat(), [0.0, [0, 0, 0], {}])
                hours = total
                job_hours = sorted(((k, round(v, 2)) for k, v in jobs.items()),
                                   key=lambda kv: -kv[1])
                level = 0 if hours <= 0 else min(4, math.ceil(hours / 3))
                if level:
                    strength = level / 4
                    channels = [round(255 * (1 - strength) + (sums[i] / hours) * strength)
                                for i in range(3)]
                    color = "rgb(%d,%d,%d)" % tuple(channels)
                else:
                    color = "#ebedf0"
                column.append({"day": day, "label": day_label(day.isoformat()),
                               "hours": hours, "level": level, "future": day > today,
                               "color": color, "jobs": job_hours})
            grid.append(column)
        return grid

    # --- billing -------------------------------------------------------------
    def clients(self) -> list[dict]:
        out = []
        for r in self.q("SELECT * FROM clients ORDER BY id"):
            c = dict(r)
            c["prefixes"] = json.loads(c.get("prefixes") or "[]")
            out.append(c)
        return out

    def client(self, client_id: str) -> dict | None:
        rows = self.q("SELECT * FROM clients WHERE id=?", client_id)
        if not rows:
            return None
        c = dict(rows[0])
        c["prefixes"] = json.loads(c.get("prefixes") or "[]")
        return c

    def items(self, status: str | None = None, client: str | None = None) -> list[dict]:
        sql = "SELECT * FROM items WHERE 1=1"
        args: list = []
        if status and status != "all":
            sql += " AND status = ?"
            args.append(status)
        if client:
            sql += " AND client = ?"
            args.append(client)
        sql += " ORDER BY date DESC, id DESC"
        out = []
        for r in self.q(sql, *args):
            d = dict(r)
            d["label"] = day_label(d.get("date") or "")
            out.append(d)
        return out

    def item(self, name: str) -> dict | None:
        rows = self.q("SELECT * FROM items WHERE id=?", name)
        return dict(rows[0]) if rows else None

    def mileage(self, status: str | None = None, client: str | None = None) -> list[dict]:
        sql = "SELECT * FROM mileage WHERE 1=1"
        args: list = []
        if status and status != "all":
            sql += " AND status = ?"
            args.append(status)
        if client:
            sql += " AND client = ?"
            args.append(client)
        sql += " ORDER BY date DESC, id DESC"
        out = []
        for r in self.q(sql, *args):
            d = dict(r)
            d["label"] = day_label(d.get("date") or "")
            d["span"] = (f"{d['start_time'][:5]}-{d['end_time'][:5]}"
                         if d.get("start_time") and d.get("end_time") else "")
            out.append(d)
        return out

    def trip(self, name: str) -> dict | None:
        rows = self.q("SELECT * FROM mileage WHERE id=?", name)
        return dict(rows[0]) if rows else None

    def bills(self, status: str | None = "active", client: str | None = None) -> list[dict]:
        sql = "SELECT * FROM bills WHERE 1=1"
        args: list = []
        if status == "active":
            sql += " AND status IN ('draft','sent')"
        elif status and status != "all":
            sql += " AND status = ?"
            args.append(status)
        if client:
            sql += " AND client = ?"
            args.append(client)
        sql += (" ORDER BY CASE WHEN status IN ('void','paid') THEN 1 ELSE 0 END, "
                "number DESC")
        return [dict(r) for r in self.q(sql, *args)]

    def bill(self, number: str) -> dict | None:
        rows = self.q("SELECT * FROM bills WHERE number=?", number)
        if not rows:
            return None
        b = dict(rows[0])
        b["client_snapshot"] = json.loads(b.get("client_snapshot") or "{}")
        b["sender_snapshot"] = json.loads(b.get("sender_snapshot") or "{}")
        b["lines"] = [dict(r) for r in self.q(
            "SELECT * FROM bill_lines WHERE number=? ORDER BY ord", number)]
        b["payments"] = [dict(r) for r in self.q(
            "SELECT * FROM payments WHERE number=? ORDER BY ord", number)]
        b["entries"] = [r[0] for r in self.q(
            "SELECT ref FROM bill_entries WHERE number=? ORDER BY ref", number)]
        b["items"] = [r[0] for r in self.q(
            "SELECT ref FROM bill_items WHERE number=? ORDER BY ref", number)]
        b["mileage"] = [r[0] for r in self.q(
            "SELECT ref FROM bill_mileage WHERE number=? ORDER BY ref", number)]
        return b

    def aging(self) -> list[dict]:
        """Outstanding totals by client, with the oldest overdue bill."""
        rows = self.q("SELECT client, count(*) AS n, sum(balance) AS due, min(due) AS oldest "
                      "FROM bills WHERE status IN ('sent','paid') AND balance > 0 "
                      "GROUP BY client ORDER BY client")
        return [dict(r) for r in rows]

    def summary_text(self) -> str:
        s = self.summary()
        who = f"{self.user}: " if self.user else ""
        return (f"{who}{s['entries']} entries · {s['total']} total · "
                f"{s['billed']} billed · {s['ate']} ate · {s['pending']} pending" +
                (f" · {s['open']} running" if s["open"] else ""))
