"""`timr server`: stdlib HTTP server + Jinja2 templates (spec §8)."""
from __future__ import annotations

import json
import mimetypes
import re
import sys
import threading
import traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

from jinja2 import Environment, PackageLoader, select_autoescape

from .api import Timer
from .paths import STATE_DIR
from .writes import WriteError, edit as write_edit, mark as write_mark, \
    start as write_start, stop as write_stop

STATIC = Path(__file__).parent / "static"
COOKIE = "timr_user"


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
        self.env.globals.update(app=self, now=datetime.now, static=self.static_url)
        self.env.filters.update(q=lambda s: quote(str(s)))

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
        ("GET", r"/entries", "entries"),
        ("GET", r"/edit/(?P<line>\d+)", "edit"),
        ("POST", r"/edit/(?P<line>\d+)", "edit_save"),
        ("POST", r"/start", "start"),
        ("POST", r"/stop", "stop"),
        ("POST", r"/mark", "mark"),
        ("GET", r"/lint", "lint"),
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
        if not user or user not in self.timer.users():
            return None
        return self.timer.for_user(user)

    def _back(self, form) -> str:
        nxt = form.get("next", "/")
        return nxt if nxt.startswith("/") and not nxt.startswith("//") else "/"

    # --- pages ----------------------------------------------------------------
    def r_home(self, query, user=None, **_):
        t = self._scoped(user)
        if t is None:
            return self.r_people(query)
        return self.page("home.html", user=user, open=t.open_entry(), recent=t.recent(30),
                         totals=t.totals(), summary=t.summary(), jobs=t.jobs(),
                         warnings=len(t.warnings()))

    def r_people(self, query, **_):
        return self.page("people.html", people=self.timer.users(), user=None,
                         warnings=len(self.timer.warnings()))

    def r_entries(self, query, user=None, **_):
        t = self._scoped(user)
        if t is None:
            raise Redirect("/people")
        job, status = query.get("job", ""), query.get("status", "all")
        return self.page("entries.html", user=user, rows=t.entries(job=job or None, status=status),
                         job=job, status=status, jobs=t.jobs(), by_day=t.by_day(status),
                         totals=t.totals(status), summary=t.summary(),
                         warnings=len(t.warnings()))

    def r_edit(self, line, user=None, **_):
        t = self._scoped(user)
        e = t.entry(f"{user}.md:{line}") if t else None
        if e is None:
            raise NotFound()
        return self.page("edit.html", user=user, e=e, jobs=t.jobs(), warnings=len(t.warnings()))

    def r_edit_save(self, line, form, user=None, **_):
        t = self._scoped(user)
        if t is None:
            raise Redirect("/people")
        write_edit(self.timer.root, user, f"{user}.md:{line}",
                   job=form.get("job", ""), description=form.get("description", ""),
                   start=form.get("start", ""), end=form.get("end", ""),
                   status=form.get("status", "pending"))
        self.timer.refresh()
        raise Redirect("/entries")

    def r_start(self, form, user=None, **_):
        if self._scoped(user) is None:
            raise Redirect("/people")
        write_start(self.timer.root, user, form.get("job", ""), form.get("description", ""),
                    at=datetime.fromisoformat(form["at"]) if form.get("at") else None)
        self.timer.refresh()
        raise Redirect(self._back(form))

    def r_stop(self, form, user=None, **_):
        if self._scoped(user) is None:
            raise Redirect("/people")
        write_stop(self.timer.root, user,
                   at=datetime.fromisoformat(form["at"]) if form.get("at") else None)
        self.timer.refresh()
        raise Redirect(self._back(form))

    def r_mark(self, form, user=None, **_):
        if self._scoped(user) is None:
            raise Redirect("/people")
        write_mark(self.timer.root, user, form.get("ref", ""), form.get("status", "pending"))
        self.timer.refresh()
        raise Redirect(self._back(form))

    def r_lint(self, query, user=None, **_):
        t = self._scoped(user) or self.timer
        return self.page("lint.html", user=user, rows=t.warnings(include_info=query.get("all") == "1"),
                         warnings=len(self.timer.warnings()))

    def r_api_status(self, user=None, **_):
        t = self._scoped(user)
        e = t.open_entry() if t else None
        body = {"user": user, "open": e, "now": datetime.now().isoformat(timespec="minutes"),
                "summary": t.summary() if t else None, "people": self.timer.users()}
        return "application/json", json.dumps(body)

    def r_manifest(self, **_):
        return ("application/manifest+json", json.dumps({
            "name": "timr", "short_name": "timr", "start_url": "/",
            "display": "standalone", "background_color": "#f7f7f4", "theme_color": "#2f6b3a",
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
                    if n > 1024 * 1024:
                        return self._send(413, b"too large", "text/plain")
                    body = self.rfile.read(n)
                    ctype = self.headers.get("Content-Type", "")
                    if ctype.startswith("multipart/form-data"):
                        form, files = parse_multipart(body, ctype)
                    else:
                        form = Form(parse_qs(body.decode("utf-8"), keep_blank_values=True))
                user = cookie_user(self.headers.get("Cookie", ""))
                with app.timer.index.lock:
                    out = app.dispatch(method, path, query, form, files, user=user)
                if isinstance(out, tuple):
                    return self._send(200, out[1].encode("utf-8"), out[0])
                return self._send(200, out.encode("utf-8"))
            except Redirect as r:
                self._send(303, b"", headers={"Location": r.url})
            except NotFound:
                self._send(404, app.page("error.html", title="Not found", message=f"Nothing at {path}",
                                         user=None, warnings=0).encode("utf-8"))
            except (WriteError, KeyError, ValueError) as e:
                msg = str(e) if isinstance(e, WriteError) else f"{type(e).__name__}: {e}"
                if path.startswith("/api/"):
                    return self._send(400, json.dumps({"error": msg}).encode(), "application/json")
                self._send(400, app.page("error.html", title="Couldn't save", message=msg,
                                         user=None, warnings=0).encode("utf-8"))
            except Exception:
                tb = traceback.format_exc()
                print(tb)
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
