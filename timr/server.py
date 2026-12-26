"""`timr server`: stdlib HTTP server + Jinja2 templates (spec §8)."""
from __future__ import annotations

import json
import mimetypes
import os
import re
import sys
import tempfile
import threading
import time
import traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlencode, urlparse

from jinja2 import Environment, PackageLoader, select_autoescape

from . import backup, billing, config as config_mod, pdf as pdf_mod, writes_billing, \
    writes_config, writes_mileage
from .api import Timer
from .model import format_day, parse_day
from .when import parse_when
from .paths import STATE_DIR
from .writes import WriteError, add as write_add, delete as write_delete, edit as write_edit, \
    mark as write_mark, start as write_start, stop as write_stop

STATIC = Path(__file__).parent / "static"
COOKIE = "timr_user"
MAX_UPLOAD = 100 * 1024 * 1024   # zip imports; ordinary forms stay at 1 MB below


class Redirect(Exception):
    def __init__(self, url: str):
        self.url = url


class NotFound(Exception):
    pass


class Form(dict):
    """Single values by key; all values with getlist()."""

    def __init__(self, multi: dict[str, list[str]]):
        super().__init__({k: v[-1] for k, v in multi.items()})
        self.multi = multi

    def getlist(self, key):
        return self.multi.get(key, [])


def parse_multipart(body: bytes, content_type: str):
    m = re.search(r'boundary="?([^";]+)"?', content_type)
    if not m:
        raise WriteError("bad upload")
    boundary = b"--" + m.group(1).encode()
    fields: dict[str, list[str]] = {}
    files = {}
    for part in body.split(boundary)[1:]:
        if part.startswith(b"--"):
            break
        head, _, data = part.lstrip(b"\r\n").partition(b"\r\n\r\n")
        data = data[:-2] if data.endswith(b"\r\n") else data
        disp = re.search(rb'name="([^"]*)"(?:; filename="([^"]*)")?', head)
        if not disp:
            continue
        name = disp.group(1).decode()
        if disp.group(2) is not None:
            files[name] = (disp.group(2).decode("utf-8", "replace"), data)
        else:
            fields.setdefault(name, []).append(data.decode("utf-8", "replace"))
    return Form(fields), files


def cookie_user(header: str) -> str | None:
    for part in (header or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE:
            return unquote(v)
    return None


class App:
    def __init__(self, timer: Timer):
        self.timer = timer
        self.env = Environment(loader=PackageLoader("timr", "templates"),
                               autoescape=select_autoescape(["html"]),
                               trim_blocks=True, lstrip_blocks=True)
        self.env.globals.update(app=self, now=datetime.now, static=self.static_url,
                                job_style=self.job_style)
        self.env.filters.update(
            q=lambda s: quote(str(s)),
            day=lambda v: format_day(billing.as_date(v)) if billing.as_date(v) else str(v or ""),
            iso=lambda v: billing.as_date(v).isoformat() if billing.as_date(v) else str(v or ""),
        )

    def job_style(self, job: str) -> str:
        """Inline CSS for a job chip, from the regex rules in timr.yaml."""
        color = self.timer.config.job_color(job or "")
        return f"color:{color};background-color:{color}1a;border-color:{color}66" if color else ""

    @staticmethod
    def static_url(rel: str) -> str:
        try:
            v = int((STATIC / rel).stat().st_mtime)
        except OSError:
            v = 0
        return f"/static/{rel}?v={v}"

    def page(self, name: str, **ctx) -> str:
        return self.env.get_template(name).render(**ctx)

    ROUTES = [
        ("GET", r"/", "home"),
        ("GET", r"/people", "people"),
        ("GET", r"/entries", "records"),
        ("GET", r"/hours", "records"),
        ("GET", r"/items", "records"),
        ("GET", r"/records", "records"),
        ("GET", r"/edit/(?P<line>\d+)", "edit"),
        ("POST", r"/edit/(?P<line>\d+)", "edit_save"),
        ("POST", r"/edit/(?P<line>\d+)/delete", "entry_delete"),
        ("POST", r"/start", "start"),
        ("POST", r"/add", "add"),
        ("POST", r"/stop", "stop"),
        ("POST", r"/mark", "mark"),
        ("POST", r"/bulk-mark", "bulk_mark"),
        ("GET", r"/bills", "bills"),
        ("GET", r"/bills/new-fixed", "fixed_bid_form"),
        ("POST", r"/bills/new-fixed", "fixed_bid_create"),
        ("POST", r"/bills/new", "bill_new"),
        ("GET", r"/bills/(?P<number>[^/]+)/edit", "bill_edit"),
        ("POST", r"/bills/(?P<number>[^/]+)/edit", "bill_edit_save"),
        ("POST", r"/bills/(?P<number>[^/]+)/send", "bill_send"),
        ("POST", r"/bills/(?P<number>[^/]+)/void", "bill_void"),
        ("POST", r"/bills/(?P<number>[^/]+)/delete", "bill_delete"),
        ("POST", r"/bills/(?P<number>[^/]+)/payment", "bill_payment"),
        ("GET", r"/bills/(?P<number>[^/]+)/pdf", "bill_pdf"),
        ("GET", r"/bills/(?P<number>[^/]+)", "bill"),
        ("GET", r"/settings", "settings"),
        ("POST", r"/settings", "settings_save"),
        ("GET", r"/clients", "clients"),
        ("GET", r"/clients/new", "client_new"),
        ("POST", r"/clients/new", "client_new_save"),
        ("GET", r"/clients/(?P<cid>[^/]+)/edit", "client_edit"),
        ("POST", r"/clients/(?P<cid>[^/]+)/edit", "client_edit_save"),
        ("POST", r"/mileage/new", "mileage_new"),
        ("POST", r"/mileage/mark", "mileage_mark"),
        ("POST", r"/mileage/stop", "mileage_stop"),
        ("GET", r"/mileage/(?P<mid>[^/]+)/edit", "mileage_edit"),
        ("POST", r"/mileage/(?P<mid>[^/]+)/edit", "mileage_edit_save"),
        ("GET", r"/items", "items"),
        ("GET", r"/items/new", "item_new"),
        ("POST", r"/items/new", "item_new_save"),
        ("POST", r"/items/mark", "items_mark"),
        ("GET", r"/items/(?P<iid>[^/]+)/receipt", "item_receipt"),
        ("GET", r"/items/(?P<iid>[^/]+)/edit", "item_edit"),
        ("POST", r"/items/(?P<iid>[^/]+)/edit", "item_edit_save"),
        ("GET", r"/lint", "lint"),
        ("GET", r"/backup", "backup"),
        ("GET", r"/backup/export", "backup_export"),
        ("POST", r"/backup/import", "backup_import"),
        ("GET", r"/api/status", "api_status"),
        ("GET", r"/manifest\.webmanifest", "manifest"),
    ]

    def dispatch(self, method: str, path: str, query: dict, form: dict, files: dict,
                 user: str | None = None):
        for m, pattern, name in self.ROUTES:
            if m != method:
                continue
            mt = re.fullmatch(pattern, path)
            if mt:
                kw = {k: unquote(v) for k, v in mt.groupdict().items()}
                return getattr(self, "r_" + name)(query=query, form=form, files=files,
                                                  user=user, **kw)
        raise NotFound()

    def _scoped(self, user: str | None):
        if not user:
            return None
        known = self.timer.users()
        if user not in known and known:
            return None
        return self.timer.for_user(user)

    def _back(self, form) -> str:
        nxt = form.get("next", "/")
        return nxt if nxt.startswith("/") and not nxt.startswith("//") else "/"

    @staticmethod
    @staticmethod
    def _when(form, key: str):
        """One datetime field, parsed strictly; bad input raises WriteError."""
        raw = form.get(key) or form.get(key + "_picker") or ""
        if not raw:
            return None
        got = parse_when(raw)
        if got is None:
            raise WriteError("time must be HH:MM, YYYY-MM-DD HH:MM or YYYYMONDD HH:MM")
        return got

    def _check_own(self, user: str, ref: str) -> None:
        from .api import parse_ref
        try:
            kind, ident = parse_ref(ref)
        except ValueError:
            raise WriteError("bad reference") from None
        if kind != "entry":
            return
        owner = self.timer.q1("SELECT user FROM entries WHERE id=?", ident)
        if owner and owner != user:
            raise WriteError("that entry belongs to another person")

    # --- pages ----------------------------------------------------------------
    def r_home(self, query, user=None, **_):
        t = self._scoped(user)
        if t is None:
            return self.r_people(query)
        vehicles = sorted({x["vehicle"] for x in self.timer.mileage() if x.get("vehicle")})
        activity = t.activity()
        activity_hours = round(sum(c["hours"] for week in activity for c in week), 1)
        return self.page("home.html", user=user, vehicles=vehicles,
                         open_entries=t.open_entries(), open_trips=t.open_trips(),
                         activity=activity, activity_hours=activity_hours,
                         jobs=t.jobs(), clients=self.timer.clients(),
                         warnings=len(t.warnings()))

    def r_people(self, query, **_):
        return self.page("people.html", people=self.timer.users(), user=None,
                         warnings=len(self.timer.warnings()))

    def r_records(self, query, user=None, **_):
        t = self._scoped(user)
        if t is None:
            raise Redirect("/people")
        job, status = query.get("job", ""), query.get("status", "all")
        q = query.get("q", "")
        needle = q.strip().lower()

        def match(*parts):
            return not needle or needle in " ".join(str(p or "") for p in parts).lower()

        rows = []
        for e in t.entries(newest=True):
            if status != "all" and e["status"] != status:
                continue
            if job and not (e["job"] == job or e["job"].startswith(job + "/")):
                continue
            if not match(e["job"], e["description"]):
                continue
            rows.append({"ref": e["ref"], "kind": "Hours", "label": e["label"],
                         "sort_date": e["start"] or "",
                         "value": e["duration"], "sort": e["minutes"] or 0,
                         "job": e["job"], "description": e["description"],
                         "status": e["status"], "bill": e["billed_by"],
                         "receipt": "", "href": f"/edit/{e['id']}"})
        for i in self.timer.items():
            if status != "all" and i["status"] != status:
                continue
            if job and not (i["client"] == job or i["job"] == job):
                continue
            if not match(i["description"], i["vendor"], i["client"], i["job"]):
                continue
            rows.append({"ref": i["ref"], "kind": "Item", "label": i["label"],
                         "sort_date": (parse_day(i.get("date")).isoformat()
                                       if parse_day(i.get("date")) else ""),
                         "value": f"${float(i['amount'] or 0):,.2f}", "sort": float(i["amount"] or 0),
                         "job": i["job"] or i["client"], "description": i["description"],
                         "status": i["status"], "bill": i["bill"],
                         "receipt": i["receipt"], "href": f"/items/{i['id']}/edit"})
        for x in self.timer.mileage():
            if status != "all" and x["status"] != status:
                continue
            if job and not (x["client"] == job or x["vehicle"] == job):
                continue
            if not match(x["description"], x["vehicle"], x["client"]):
                continue
            rows.append({"ref": x["ref"], "kind": "Mileage",
                         "label": x["label"] + (f" {x['span']}" if x["span"] else ""),
                         "sort_date": (parse_day(x.get("date")).isoformat()
                                       if parse_day(x.get("date")) else ""),
                         "value": f"{float(x['miles'] or 0):,.1f} mi", "sort": float(x["miles"] or 0),
                         "job": x["client"] or x["vehicle"], "description": x["description"],
                         "status": x["status"], "bill": x["bill"],
                         "receipt": "", "href": f"/mileage/{x['id']}/edit"})
        rows.sort(key=lambda r: (r["sort_date"], r["ref"]), reverse=True)
        return self.page("records.html", user=user, rows=rows,
                         clients=self.timer.clients(), job=job, status=status, q=q,
                         back="/records?" + urlencode({k: v for k, v in query.items() if v}),
                         by_day=t.by_day(status), totals=t.totals(status), summary=t.summary(),
                         warnings=len(t.warnings()))

    def r_edit(self, line, user=None, **_):
        t = self._scoped(user)
        e = t.entry(f"e{line}") if t else None
        if e is None:
            raise NotFound()
        return self.page("edit.html", user=user, e=e, jobs=t.jobs(), warnings=len(t.warnings()))

    def r_entry_delete(self, line, user=None, **_):
        if self._scoped(user) is None:
            raise Redirect("/people")
        write_delete(self.timer.root, user, f"e{line}")
        self.timer.refresh()
        raise Redirect("/")

    def r_edit_save(self, line, form, user=None, **_):
        t = self._scoped(user)
        if t is None:
            raise Redirect("/people")
        write_edit(self.timer.root, user, f"e{line}",
                   job=form.get("job", ""), description=form.get("description", ""),
                   start=form.get("start", ""), end=form.get("end", ""),
                   status=form.get("status", "pending"))
        self.timer.refresh()
        raise Redirect("/entries")

    def r_start(self, form, user=None, **_):
        if self._scoped(user) is None:
            raise Redirect("/people")
        write_start(self.timer.root, user, form.get("job", ""), form.get("description", ""),
                    at=self._when(form, "at"))
        self.timer.refresh()
        raise Redirect(self._back(form))

    def r_add(self, form, user=None, **_):
        """Record a complete, back-dated event in one go."""
        if self._scoped(user) is None:
            raise Redirect("/people")
        write_add(self.timer.root, user, form.get("job", ""), form.get("description", ""),
                  form.get("at") or form.get("at_picker") or form.get("start", ""),
                  form.get("end") or form.get("end_picker", ""),
                  status=form.get("status", "pending"))
        self.timer.refresh()
        raise Redirect(self._back(form))

    def r_stop(self, form, user=None, **_):
        if self._scoped(user) is None:
            raise Redirect("/people")
        at = self._when(form, "at")
        write_stop(self.timer.root, user, at=at, description=form.get("description"),
                   ref=form.get("ref") or None)
        self.timer.refresh()
        raise Redirect(self._back(form))

    def r_mark(self, form, user=None, **_):
        if self._scoped(user) is None:
            raise Redirect("/people")
        ref = form.get("ref", "")
        self._check_own(user, ref)
        write_mark(self.timer.root, user, ref, form.get("status", "pending"))
        self.timer.refresh()
        raise Redirect(self._back(form))

    def r_bulk_mark(self, form, user=None, **_):
        if self._scoped(user) is None:
            raise Redirect("/people")
        status = form.get("status", "pending")
        refs = form.getlist("refs")
        for ref in refs:
            self._check_own(user, ref)
            write_mark(self.timer.root, user, ref, status)
        if refs:
            self.timer.refresh()
        raise Redirect(self._back(form))

    # --- billing -------------------------------------------------------------
    def _bctx(self, **kw):
        return dict(user=None, warnings=len(self.timer.warnings()), **kw)

    @staticmethod
    def _lines_from_form(form) -> list[dict]:
        keys = ("kind", "description", "job", "hours", "rate", "qty",
                "unit_price", "markup", "miles", "amount", "show")
        vals = {k: form.getlist(k) for k in keys}
        # Each row submits a hidden 0 and, only when checked, a checkbox 1.
        # Walk the list row by row; a simple index into it misaligns as soon as
        # any row is unchecked (as in "make this hidden line visible").
        show_vals = list(vals["show"])
        cursor = 0
        lines = []
        for i in range(len(vals["kind"])):
            if cursor < len(show_vals) and show_vals[cursor] == "0":
                cursor += 1
                show = cursor < len(show_vals) and show_vals[cursor] == "1"
                if show:
                    cursor += 1
            elif cursor < len(show_vals):
                show = show_vals[cursor] == "1"
                cursor += 1
            else:
                show = True
            def g(k, default=""):
                arr = vals[k]
                return arr[i] if i < len(arr) else default
            if not any(g(k) for k in ("description", "job", "hours", "amount")):
                continue
            lines.append({"kind": g("kind") or "item", "description": g("description"),
                          "job": g("job"), "hours": g("hours") or 0, "rate": g("rate") or 0,
                          "qty": g("qty") or 1, "unit_price": g("unit_price") or 0,
                          "markup": g("markup") or 0, "miles": g("miles") or 0,
                          "amount": g("amount") or 0, "show": show})
        return lines

    def r_bills(self, query, **_):
        t = self.timer
        status = query.get("status", "active")
        client = query.get("client", "")
        return self.page("bills.html", **self._bctx(
            bills=t.bills(status, client or None), clients=t.clients(), aging=t.aging(),
            status=status, client=client))

    def r_bill(self, number, **_):
        b = self.timer.bill(number)
        if b is None:
            raise NotFound()
        return self.page("bill.html", **self._bctx(bill=b))

    def r_fixed_bid_form(self, **_):
        return self.page("fixed_bid.html", **self._bctx(clients=self.timer.clients()))

    def r_fixed_bid_create(self, form, **_):
        try:
            total = float(form.get("total", "") or 0)
            deposit = float(form.get("deposit", "") or 0)
        except ValueError:
            raise WriteError("total and deposit must be numbers") from None
        issued = billing.as_date(form.get("issued", ""))
        number = writes_billing.create_fixed_bid(
            self.timer.root, form.get("client", ""), form.get("job", ""),
            form.get("description", ""), total, deposit,
            issued=issued, terms=form.get("terms") or None, notes=form.get("notes", ""))
        self.timer.refresh()
        raise Redirect(f"/bills/{number}/edit")

    def r_bill_new(self, form, **_):
        refs = form.getlist("refs")
        number = writes_billing.create_bill(self.timer.root, refs, form.get("client") or None)
        self.timer.refresh()
        raise Redirect(f"/bills/{number}/edit")

    def r_bill_edit(self, number, **_):
        b = self.timer.bill(number)
        if b is None:
            raise NotFound()
        return self.page("bill_edit.html", **self._bctx(bill=b, clients=self.timer.clients()))

    def r_bill_edit_save(self, number, form, **_):
        b = self.timer.bill(number)
        if b is None:
            raise NotFound()
        client_id = form.get("client", "")
        fields = {"client": client_id, "terms": form.get("terms", ""),
                  "issued": form.get("issued", ""), "notes": form.get("notes", ""),
                  "lines": self._lines_from_form(form)}
        client = self.timer.client(client_id)
        if client:
            fields["client_snapshot"] = {k: client.get(k, "")
                                         for k in ("name", "address", "contact", "email", "phone")}
        writes_billing.save_bill(self.timer.root, number, fields, fields["notes"])
        self.timer.refresh()
        raise Redirect(f"/bills/{number}")

    def r_bill_send(self, number, **_):
        writes_billing.send_bill(self.timer.root, number)
        self.timer.refresh()
        raise Redirect(f"/bills/{number}")

    def r_bill_void(self, number, **_):
        writes_billing.void_bill(self.timer.root, number)
        self.timer.refresh()
        raise Redirect(f"/bills/{number}")

    def r_bill_delete(self, number, **_):
        writes_billing.delete_bill(self.timer.root, number)
        self.timer.refresh()
        raise Redirect("/bills")

    def r_bill_payment(self, number, form, **_):
        try:
            amount = float(form.get("amount", ""))
        except ValueError:
            raise WriteError("payment amount must be a number") from None
        writes_billing.add_payment(self.timer.root, number, form.get("date", ""), amount,
                                   form.get("method", ""), form.get("note", ""))
        self.timer.refresh()
        raise Redirect(f"/bills/{number}")

    def r_bill_pdf(self, number, **_):
        b = self.timer.bill(number)
        if b is None:
            raise NotFound()
        return "application/pdf", pdf_mod.render(b)

    # --- settings -------------------------------------------------------------
    def r_settings(self, query, **_):
        cfg = self.timer.config
        return self.page("settings.html", **self._bctx(
            config=cfg, colors=cfg.colors, palette=sorted(config_mod.COLOR_NAMES),
            **self._backup_ctx(query)))

    def r_settings_save(self, form, **_):
        keys = ("timezone", "round", "user", "default_terms", "invoice_format",
                "default_markup", "invoice_start")
        fields = {k: form.get(k, "") for k in keys}
        for k in config_mod.DEFAULTS["business"]:
            fields["business_" + k] = form.get("business_" + k, "")
        colors = list(zip(form.getlist("color_match"), form.getlist("color_value")))
        writes_config.save(self.timer.root, fields, colors)
        self.timer.refresh()
        raise Redirect("/settings")

    # --- clients -------------------------------------------------------------
    @staticmethod
    def _client_form(form) -> dict:
        raw = form.get("prefixes", "")
        prefixes = [x.strip() for x in re.split(r"[,\n]", raw) if x.strip()]
        return {k: form.get(k, "") for k in ("name", "address", "contact", "email", "phone", "terms")} | {
            "rate": form.get("rate", "") or 0, "markup": form.get("markup", "") or 0,
            "prefixes": prefixes}

    def r_clients(self, **_):
        return self.page("clients.html", **self._bctx(clients=self.timer.clients()))

    def r_client_new(self, **_):
        return self.page("client_edit.html", **self._bctx(client={}, new=True))

    def r_client_new_save(self, form, **_):
        name = writes_billing.save_client(self.timer.root, form.get("id", ""),
                                          self._client_form(form), form.get("notes", ""))
        self.timer.refresh()
        raise Redirect(f"/clients/{name}/edit")

    def r_client_edit(self, cid, **_):
        c = self.timer.client(cid)
        if c is None:
            raise NotFound()
        return self.page("client_edit.html", **self._bctx(client=c, new=False))

    def r_client_edit_save(self, cid, form, **_):
        fields = self._client_form(form)
        fields["id"] = cid
        writes_billing.save_client(self.timer.root, cid, fields, form.get("notes", ""))
        self.timer.refresh()
        raise Redirect("/clients")

    # --- items ---------------------------------------------------------------
    @staticmethod
    def _item_form(form) -> dict:
        return {k: form.get(k, "") for k in
                ("date", "description", "vendor", "client", "job", "amount", "status")} | {
            "markup": form.get("markup", "")}

    # --- mileage --------------------------------------------------------------
    @staticmethod
    def _trip_form(form) -> dict:
        return {k: form.get(k, "") for k in
                ("date", "vehicle", "start_miles", "end_miles", "start_time",
                 "end_date", "end_time", "client", "description", "rate", "status")}

    def r_mileage_new(self, form, **_):
        writes_mileage.create_trip(self.timer.root, self._trip_form(form),
                                    form.get("notes", ""))
        self.timer.refresh()
        raise Redirect(self._back(form))

    def r_mileage_mark(self, form, **_):
        status = form.get("status", "pending")
        for ref in form.getlist("refs"):
            try:
                from .api import parse_ref
                kind, _ = parse_ref(ref)
            except ValueError:
                continue
            if kind == "trip":
                writes_mileage.set_status(self.timer.root, ref, status)
        self.timer.refresh()
        raise Redirect(self._back(form))

    def r_mileage_stop(self, form, **_):
        writes_mileage.stop_trip(self.timer.root, form.get("ref", ""),
                                 form.get("end_miles", ""), form.get("end_time", ""),
                                 form.get("description"), form.get("end_date", ""))
        self.timer.refresh()
        raise Redirect(self._back(form))

    def r_mileage_edit(self, mid, **_):
        trip = self.timer.trip(f"m{mid}")
        if trip is None:
            raise NotFound()
        return self.page("mileage_edit.html", **self._bctx(trip=trip,
                                                            clients=self.timer.clients()))

    def r_mileage_edit_save(self, mid, form, **_):
        writes_mileage.edit_trip(self.timer.root, f"m{mid}", self._trip_form(form))
        self.timer.refresh()
        raise Redirect("/")

    def r_items(self, query, **_):
        return self.page("items.html", **self._bctx(
            rows=self.timer.items(query.get("status", "all"), query.get("client", "") or None),
            clients=self.timer.clients(), status=query.get("status", "all"),
            client=query.get("client", "")))

    def r_item_new(self, **_):
        return self.page("item_edit.html", **self._bctx(item={}, new=True,
                                                        clients=self.timer.clients()))

    def r_item_new_save(self, form, files, **_):
        receipt = files.get("receipt")
        name = writes_billing.create_item(
            self.timer.root, self._item_form(form), form.get("notes", ""),
            receipt[0] if receipt else "", receipt[1] if receipt else None)
        self.timer.refresh()
        raise Redirect("/items")

    def r_items_mark(self, form, **_):
        status = form.get("status", "pending")
        for ref in form.getlist("refs"):
            try:
                from .api import parse_ref
                kind, _ = parse_ref(ref)
            except ValueError:
                continue
            if kind == "item":
                writes_billing.set_item_status(self.timer.root, ref, status)
        self.timer.refresh()
        raise Redirect(self._back(form))

    def r_item_receipt(self, iid, **_):
        item = self.timer.item(f"i{iid}")
        if item is None or not item.get("receipt"):
            raise NotFound()
        path = writes_billing.under_item(self.timer.root, item["receipt"])
        if not path.exists():
            raise NotFound()
        return ("file", path)

    def r_item_edit(self, iid, **_):
        item = self.timer.item(f"i{iid}")
        if item is None:
            raise NotFound()
        return self.page("item_edit.html", **self._bctx(item=item, new=False,
                                                        clients=self.timer.clients()))

    def r_item_edit_save(self, iid, form, files, **_):
        receipt = files.get("receipt")
        writes_billing.update_item(self.timer.root, f"i{iid}", self._item_form(form),
                                   receipt[0] if receipt else "",
                                   receipt[1] if receipt else None)
        self.timer.refresh()
        raise Redirect("/items")

    def r_lint(self, query, user=None, **_):
        t = self._scoped(user) or self.timer
        return self.page("lint.html", user=user, rows=t.warnings(include_info=query.get("all") == "1"),
                         warnings=len(self.timer.warnings()))

    # --- backup --------------------------------------------------------------
    def _backup_ctx(self, query) -> dict:
        files = backup.source_files(self.timer.root)
        size = sum(p.stat().st_size for p in files)
        result = ""
        if query.get("imported"):
            def n(key):
                try:
                    return int(query.get(key, 0))
                except (TypeError, ValueError):
                    return 0
            parts = [f"{n('added')} added", f"{n('updated')} updated",
                     f"{n('skipped')} skipped"]
            if n("rejected"):
                parts.append(f"{n('rejected')} refused")
            result = "Imported: " + ", ".join(parts)
        return {"count": len(files), "size": f"{size:,}", "result": result}

    def r_backup(self, query, **_):
        return self.page("backup.html", **self._bctx(**self._backup_ctx(query)))

    def r_backup_export(self, **_):
        dest = Path(tempfile.gettempdir()) / f"timr-backup-{os.getpid()}-{time.time_ns()}.zip"
        info = backup.export_zip(self.timer.root, dest)
        headers = {"Content-Disposition": f'attachment; filename="{dest.name}"'}
        return "file", info["path"], True, headers   # delete the temp archive after sending

    def r_backup_import(self, form, files, **_):
        up = files.get("zip")
        if not up:
            raise WriteError("choose a .zip backup to import")
        name, data = up
        if Path(name).suffix.lower() != ".zip":
            raise WriteError("the backup must be a .zip file")
        # Release the open SQLite file, replace it, then reopen so the running
        # service immediately sees the restored data (no restart required).
        self.timer.close_db()
        try:
            stats = backup.import_zip(self.timer.root, data, overwrite=form.get("mode") != "skip")
        finally:
            self.timer.reopen()
        params = {"imported": "1", "added": stats["added"], "updated": stats["updated"],
                  "skipped": stats["skipped"], "rejected": len(stats["rejected"])}
        raise Redirect("/backup?" + urlencode(params))

    def r_api_status(self, user=None, **_):
        t = self._scoped(user)
        e = t.open_entry() if t else None
        body = {"user": user, "open": e, "now": datetime.now().isoformat(timespec="minutes"),
                "summary": t.summary() if t else None, "people": self.timer.users()}
        return "application/json", json.dumps(body)

    def r_manifest(self, **_):
        return ("application/manifest+json", json.dumps({
            "name": "timr", "short_name": "timr", "start_url": "/",
            "display": "standalone", "background_color": "#f7f7f4", "theme_color": "#3d2e17",
            "icons": [{"src": "/static/icon.svg", "sizes": "any", "type": "image/svg+xml"}],
        }))


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "timr"

        def log_message(self, fmt, *args):
            pass

        def _send(self, status, body: bytes, ctype="text/html; charset=utf-8", headers=None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def _same_origin(self) -> bool:
            origin = self.headers.get("Origin") or self.headers.get("Referer")
            if not origin:
                return True
            return urlparse(origin).netloc in (self.headers.get("Host"),
                                               self.headers.get("X-Forwarded-Host"))

        def _handle(self, method):
            url = urlparse(self.path)
            path = url.path
            query = {k: v[-1] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
            ajax = self.headers.get("X-timr-ajax") == "1"
            try:
                if method == "GET" and path.startswith("/static/"):
                    p = (STATIC / unquote(path[8:])).resolve()
                    if STATIC.resolve() not in p.parents or not p.is_file():
                        raise NotFound()
                    ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
                    return self._send(200, p.read_bytes(), ctype,
                                      {"Cache-Control": "max-age=86400" if "v=" in url.query else "no-cache"})
                form, files = Form({}), {}
                if method == "POST":
                    if not self._same_origin():
                        return self._send(403, b"cross-site request refused", "text/plain")
                    n = int(self.headers.get("Content-Length") or 0)
                    limit = MAX_UPLOAD if path == "/backup/import" else 1024 * 1024
                    if n > limit:
                        return self._send(413, b"too large", "text/plain")
                    body = self.rfile.read(n)
                    ctype = self.headers.get("Content-Type", "")
                    if ctype.startswith("multipart/form-data"):
                        form, files = parse_multipart(body, ctype)
                    else:
                        form = Form(parse_qs(body.decode("utf-8"), keep_blank_values=True))
                user = cookie_user(self.headers.get("Cookie", ""))
                with app.timer.db.lock:
                    out = app.dispatch(method, path, query, form, files, user=user)
                if ajax and isinstance(out, Redirect):
                    return self._send(200, json.dumps({"ok": True, "url": out.url}).encode(),
                                      "application/json")
                if isinstance(out, tuple) and out[0] == "file":
                    p = out[1]
                    ctype = "application/zip" if p.suffix.lower() == ".zip" else \
                        (mimetypes.guess_type(p.name)[0] or "application/octet-stream")
                    self._send(200, p.read_bytes(), ctype,
                               out[3] if len(out) > 3 else None)
                    if len(out) > 2 and out[2]:
                        try:
                            p.unlink()
                        except OSError:
                            pass
                    return
                if isinstance(out, tuple):
                    body = out[1]
                    return self._send(200, body if isinstance(body, bytes) else body.encode("utf-8"), out[0])
                return self._send(200, out.encode("utf-8"))
            except Redirect as r:
                if ajax:
                    return self._send(200, json.dumps({"ok": True, "url": r.url}).encode(),
                                      "application/json")
                self._send(303, b"", headers={"Location": r.url})
            except NotFound:
                self._send(404, app.page("error.html", title="Not found", message=f"Nothing at {path}",
                                         user=None, warnings=0).encode("utf-8"))
            except (WriteError, KeyError, ValueError) as e:
                msg = str(e) if isinstance(e, WriteError) else f"{type(e).__name__}: {e}"
                if ajax or path.startswith("/api/"):
                    return self._send(400, json.dumps({"error": msg}).encode(), "application/json")
                self._send(400, app.page("error.html", title="Couldn't save", message=msg,
                                         user=None, warnings=0).encode("utf-8"))
            except Exception:
                tb = traceback.format_exc()
                print(tb)
                if ajax:
                    return self._send(500, json.dumps({"error": "unexpected server error"}).encode(),
                                      "application/json")
                self._send(500, app.page("error.html", title="Error", message=tb,
                                         user=None, warnings=0).encode("utf-8"))

        do_HEAD = do_GET

    return Handler


def watch(timer: Timer, stop: threading.Event, interval: float = 2.0):
    """Pick up edits made on the CLI or in Obsidian while the server is open."""
    while not stop.wait(interval):
        try:
            timer.refresh()
        except Exception:
            traceback.print_exc()


def run(root: Path, host: str = "127.0.0.1", port: int = 8716):
    if host not in ("127.0.0.1", "localhost", "::1"):
        print("WARNING: timr has no sign-in. Anyone who can reach this port can read "
              "and change every person's data. Keep it behind a VPN or an "
              "authenticated reverse proxy.", file=sys.stderr, flush=True)
    print(f"indexing {root} …", flush=True)
    timer = Timer(root)
    print(timer.summary_text() or "no entries yet")
    if timer.warnings():
        print("see the Lint page, or run `timr lint`")
    app = App(timer)
    stop = threading.Event()
    threading.Thread(target=watch, args=(timer, stop), daemon=True).start()
    try:
        httpd = ThreadingHTTPServer((host, port), make_handler(app))
    except OSError as e:
        print(f"timr: can't listen on {host}:{port} ({e}); pick another --port", file=sys.stderr)
        stop.set()
        return 1
    print(f"timr serving {root} at http://{host}:{port}  (Ctrl+C to stop)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        httpd.server_close()
    return 0
