"""Read-side façade: the web UI and CLI ask ``Timer``, never raw SQL."""
from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, timedelta

from . import billing, config as config_mod
from .db import Database
from .model import day_label, duration_text, round_minutes

SORTS = {
    "ref": "id", "line": "id", "day": "start", "start": "start", "when": "start",
    "job": "job", "status": "status", "description": "description",
    "duration": "round((julianday(end)-julianday(start))*1440,6)",
    "time": "round((julianday(end)-julianday(start))*1440,6)",
}


def ref_for(kind: str, ident: int) -> str:
    return {"entry": "e", "item": "i", "trip": "m"}[kind] + str(ident)


def parse_ref(ref: str) -> tuple[str, int]:
    m = re.fullmatch(r"([eim])(\d+)", str(ref or "").strip())
    if not m:
        raise ValueError(f"bad reference: {ref}")
    return {"e": "entry", "i": "item", "m": "trip"}[m.group(1)], int(m.group(2))


class Timer:
    def __init__(self, root, user: str | None = None):
        self.root = root
        self.user = user
        self.db = Database(root)
        self.config = config_mod.load(root)

    def for_user(self, user: str) -> "Timer":
        t = Timer.__new__(Timer)
        t.root, t.user, t.db, t.config = self.root, user, self.db, self.config
        return t

    def refresh(self) -> bool:
        self.config = config_mod.load(self.root)
        return False

    def close_db(self) -> None:
        """Release the SQLite file so a restore can replace it."""
        self.db.db.close()

    def reopen(self) -> None:
        """Reopen after a restore replaced timr.yaml / timr.sqlite on disk."""
        self.db = Database(self.root)
        self.refresh()

    @property
    def rounding(self) -> int:
        return self.config.rounding

    def q(self, sql: str, *args):
        return self.db.q(sql, *args)

    def q1(self, sql: str, *args):
        return self.db.q1(sql, *args)

    def warnings(self, include_info: bool = False) -> list[dict]:
        return []

    def users(self) -> list[str]:
        return [r[0] for r in self.q("SELECT id FROM people ORDER BY id")]

    # --- hours ----------------------------------------------------------------
    def _row(self, r) -> dict:
        m = None
        if r["start"] and r["end"]:
            m = (datetime.fromisoformat(r["end"]) - datetime.fromisoformat(r["start"])).total_seconds() / 60
        rm = None if m is None else round_minutes(m, self.rounding)
        start, end = r["start"], r["end"]
        when = start[11:16] if start else ""
        return {
            "id": r["id"], "ref": ref_for("entry", r["id"]), "user": r["user"],
            "path": f"{r['user']}.md", "line": r["id"],
            "day": (start or "")[:10], "start": start, "end": end,
            "label": day_label((start or "")[:10], when),
            "job": r["job"], "description": r["description"], "status": r["status"],
            "minutes": m, "rounded": rm, "duration": duration_text(m, self.rounding),
            "open": end is None, "billed_by": r["billed_by"], "raw": "",
        }

    def entries(self, job: str | None = None, status: str | None = None,
                limit: int | None = None, newest: bool = False, q: str = "",
                sort: str = "start", desc: bool = False) -> list[dict]:
        sql = "SELECT * FROM entries WHERE 1=1"
        args: list = []
        if self.user:
            sql += " AND user = ?"
            args.append(self.user)
        if job:
            sql += " AND (job = ? OR job LIKE ?)"
            args += [job, job + "/%"]
        if status and status != "all":
            sql += " AND status = ?"
            args.append(status)
        if q:
            sql += " AND (job LIKE ? OR description LIKE ?)"
            args += [f"%{q}%", f"%{q}%"]
        sql += f" ORDER BY {SORTS.get(sort, 'start')} {'DESC' if desc or newest else 'ASC'}, id"
        if limit:
            sql += " LIMIT ?"
            args.append(limit)
        return [self._row(r) for r in self.q(sql, *args)]

    def entry(self, ref: str) -> dict | None:
        try:
            kind, ident = parse_ref(ref)
        except ValueError:
            return None
        if kind != "entry":
            return None
        rows = self.q("SELECT * FROM entries WHERE id=?", ident)
        return self._row(rows[0]) if rows else None

    def open_entries(self) -> list[dict]:
        sql = "SELECT * FROM entries WHERE end IS NULL"
        args: list = []
        if self.user:
            sql += " AND user = ?"
            args.append(self.user)
        sql += " ORDER BY id DESC"
        return [self._row(r) for r in self.q(sql, *args)]

    def open_entry(self) -> dict | None:
        rows = self.open_entries()
        return rows[0] if rows else None

    def recent(self, limit: int = 50) -> list[dict]:
        return self.entries(limit=limit, newest=True)

    # --- items and mileage ----------------------------------------------------
    def _item_row(self, r) -> dict:
        d = dict(r)
        d["ref"] = ref_for("item", r["id"])
        d["label"] = day_label(d.get("date") or "")
        d["path"] = f"items/{r['id']}.md"
        return d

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
        return [self._item_row(r) for r in self.q(sql, *args)]

    def item(self, ref: str) -> dict | None:
        try:
            kind, ident = parse_ref(ref)
        except ValueError:
            return None
        if kind != "item":
            return None
        rows = self.q("SELECT * FROM items WHERE id=?", ident)
        return self._item_row(rows[0]) if rows else None

    def _trip_row(self, r) -> dict:
        d = dict(r)
        d["ref"] = ref_for("trip", r["id"])
        d["label"] = day_label(d.get("date") or "")
        d["path"] = f"mileage/{r['id']}.md"
        d["span"] = (f"{d['start_time'][:5]}-{d['end_time'][:5]}"
                     if d.get("start_time") and d.get("end_time") else "")
        if d.get("end_date") and d["end_date"] != d.get("date"):
            d["span"] = f"{d['date']} -> {d['end_date']}"
        d["open"] = d.get("end_miles") is None
        return d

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
        return [self._trip_row(r) for r in self.q(sql, *args)]

    def trip(self, ref: str) -> dict | None:
        try:
            kind, ident = parse_ref(ref)
        except ValueError:
            return None
        if kind != "trip":
            return None
        rows = self.q("SELECT * FROM mileage WHERE id=?", ident)
        return self._trip_row(rows[0]) if rows else None

    def open_trips(self) -> list[dict]:
        return [self._trip_row(r) for r in self.q(
            "SELECT * FROM mileage WHERE end_miles IS NULL ORDER BY id DESC")]

    # --- clients, bills, reports ----------------------------------------------
    def clients(self) -> list[dict]:
        out = []
        for r in self.q("SELECT * FROM clients ORDER BY id"):
            c = dict(r)
            c["prefixes"] = json.loads(c.get("prefixes") or "[]")
            c["mileage_rates"] = json.loads(c.get("mileage_rates") or "{}")
            c["rates"] = json.loads(c.get("rates") or "{}")
            out.append(c)
        return out

    def client(self, client_id: str) -> dict | None:
        rows = self.q("SELECT * FROM clients WHERE id=?", client_id)
        if not rows:
            return None
        c = dict(rows[0])
        c["prefixes"] = json.loads(c.get("prefixes") or "[]")
        c["mileage_rates"] = json.loads(c.get("mileage_rates") or "{}")
        c["rates"] = json.loads(c.get("rates") or "{}")
        return c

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
        sql += (" ORDER BY CASE WHEN status IN ('void','paid') THEN 1 ELSE 0 END, number DESC")
        rows = [dict(r) for r in self.q(sql, *args)]
        for b in rows:
            t = billing.bill_totals(b | {"lines": self.bill_lines(b["number"]),
                                         "payments": self.payments(b["number"])})
            b.update(t)
        return rows

    def bill_lines(self, number: str) -> list[dict]:
        return [dict(r) for r in self.q(
            "SELECT * FROM bill_lines WHERE number=? ORDER BY ord", number)]

    def payments(self, number: str) -> list[dict]:
        return [dict(r) for r in self.q(
            "SELECT * FROM payments WHERE number=? ORDER BY ord", number)]

    def bill(self, number: str) -> dict | None:
        rows = self.q("SELECT * FROM bills WHERE number=?", number)
        if not rows:
            return None
        b = dict(rows[0])
        b["client_snapshot"] = json.loads(b.get("client_snapshot") or "{}")
        b["sender_snapshot"] = json.loads(b.get("sender_snapshot") or "{}")
        b["lines"] = self.bill_lines(number)
        b["payments"] = self.payments(number)
        b["entries"] = [r[0] for r in self.q(
            "SELECT entry_id FROM bill_entries WHERE number=? ORDER BY entry_id", number)]
        b["items"] = [r[0] for r in self.q(
            "SELECT item_id FROM bill_items WHERE number=? ORDER BY item_id", number)]
        b["mileage"] = [r[0] for r in self.q(
            "SELECT trip_id FROM bill_mileage WHERE number=? ORDER BY trip_id", number)]
        b.update(billing.bill_totals(b))
        return b

    def by_day(self, status: str | None = None) -> list[dict]:
        sql = "SELECT substr(start,1,10) AS day, sum(round((julianday(end)-julianday(start))*1440, 6)) AS minutes, count(*) AS n FROM entries WHERE end IS NOT NULL"
        args: list = []
        if self.user:
            sql += " AND user = ?"
            args.append(self.user)
        if status and status != "all":
            sql += " AND status = ?"
            args.append(status)
        sql += " GROUP BY day ORDER BY day"
        return [{"day": r["day"], "label": day_label(r["day"]),
                 "minutes": r["minutes"] or 0, "count": r["n"],
                 "duration": duration_text(r["minutes"] or 0, self.rounding)}
                for r in self.q(sql, *args)]

    def totals(self, status: str | None = None) -> list[dict]:
        sql = ("SELECT job, sum(round((julianday(end)-julianday(start))*1440, 6)) AS minutes, count(*) AS n "
               "FROM entries WHERE end IS NOT NULL")
        args: list = []
        if self.user:
            sql += " AND user = ?"
            args.append(self.user)
        if status and status != "all":
            sql += " AND status = ?"
            args.append(status)
        sql += " GROUP BY job"
        acc: dict[str, list] = {}
        for r in self.q(sql, *args):
            parts = r["job"].split("/")
            for i in range(1, len(parts) + 1):
                code = "/".join(parts[:i])
                a = acc.setdefault(code, [0.0, 0])
                a[0] += r["minutes"] or 0
                a[1] += r["n"]
        return [{"job": k, "minutes": v[0], "duration": duration_text(v[0], self.rounding),
                 "count": v[1]} for k, v in sorted(acc.items())]

    def jobs(self) -> list[str]:
        sql = "SELECT job, start FROM entries"
        args: list = []
        if self.user:
            sql += " WHERE user = ?"
            args.append(self.user)
        seen: dict[str, str] = {}
        for r in self.q(sql, *args):
            parts = r["job"].split("/")
            for i in range(1, len(parts) + 1):
                code = "/".join(parts[:i])
                seen[code] = max(seen.get(code, ""), r["start"] or "")
        return [code for code, _ in sorted(seen.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)]

    def summary(self) -> dict:
        rows = self.q("SELECT status, end, round((julianday(end)-julianday(start))*1440, 6) AS minutes "
                      "FROM entries" + (" WHERE user = ?" if self.user else ""),
                      *( [self.user] if self.user else []))
        out = {"entries": len(rows), "open": 0, "billed_count": 0, "ate_count": 0,
               "pending_count": 0, "minutes": 0.0, "billed_minutes": 0.0,
               "ate_minutes": 0.0, "pending_minutes": 0.0}
        for r in rows:
            status = r["status"]
            out[f"{status}_count"] += 1
            m = r["minutes"] or 0
            out["minutes"] += m
            out[f"{status}_minutes"] += m
            if r["end"] is None:
                out["open"] += 1
        if self.rounding:
            for k in ("minutes", "billed_minutes", "ate_minutes", "pending_minutes"):
                out[k] = round_minutes(out[k], self.rounding)
        out["total"] = duration_text(out["minutes"], 0)
        out["billed"] = duration_text(out["billed_minutes"], 0)
        out["ate"] = duration_text(out["ate_minutes"], 0)
        out["pending"] = duration_text(out["pending_minutes"], 0)
        return out

    def activity(self, weeks: int = 52) -> list[list[dict]]:
        def rgb(value, default=(61, 46, 23)):
            m = re.fullmatch(r"#([0-9a-fA-F]{6})", str(value or ""))
            if not m:
                return default
            h = m.group(1)
            return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

        sql = ("SELECT substr(start,1,10) AS day, job, "
               "round((julianday(end)-julianday(start))*1440, 6) AS minutes FROM entries "
               "WHERE end IS NOT NULL")
        args: list = []
        if self.user:
            sql += " AND user = ?"
            args.append(self.user)
        mix: dict[str, list] = {}
        for r in self.q(sql, *args):
            hours = (r["minutes"] or 0) / 60
            color = rgb(self.config.job_color(r["job"]))
            entry = mix.setdefault(r["day"], [0.0, [0.0, 0.0, 0.0], {}])
            entry[0] += hours
            for i in range(3):
                entry[1][i] += color[i] * hours
            job = r["job"]
            entry[2][job] = entry[2].get(job, 0.0) + hours

        today = date.today()
        start = today - timedelta(days=today.weekday() + (weeks - 1) * 7)
        grid = []
        for w in range(weeks):
            column = []
            for d in range(7):
                day = start + timedelta(weeks=w, days=d)
                total, sums, jobs = mix.get(day.isoformat(), [0.0, [0, 0, 0], {}])
                hours = total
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
                               "color": color,
                               "jobs": sorted(((k, round(v, 2)) for k, v in jobs.items()),
                                              key=lambda kv: -kv[1])})
            grid.append(column)
        return grid

    def aging(self) -> list[dict]:
        rows = self.q("SELECT client, count(*) AS n, "
                      "sum((SELECT COALESCE(sum(amount),0) FROM bill_lines "
                      "WHERE number=bills.number AND show != 0) - "
                      "(SELECT COALESCE(sum(amount),0) FROM payments WHERE number=bills.number)) "
                      "AS due, min(due) AS oldest FROM bills "
                      "WHERE status IN ('sent','paid') GROUP BY client HAVING due > 0 "
                      "ORDER BY client")
        return [dict(r) for r in rows]

    def summary_text(self) -> str:
        s = self.summary()
        who = f"{self.user}: " if self.user else ""
        return (f"{who}{s['entries']} entries · {s['total']} total · "
                f"{s['billed']} billed · {s['ate']} ate · {s['pending']} pending" +
                (f" · {s['open']} running" if s["open"] else ""))
