import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from timr.api import Timer
from timr.server import App, make_handler


def test_ajax_save_error_is_json_without_losing_data(seeded):
    app = App(Timer(seeded))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        data = urllib.parse.urlencode({
            "job": "THF", "description": "keep me", "at": "garbage", "next": "/"
        }).encode()
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/start", data=data,
            headers={"X-timr-ajax": "1", "Cookie": "timr_user=Thad"})
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(req)
        assert exc.value.code == 400
        body = json.loads(exc.value.read())
        assert "time" in body["error"]
        assert Timer(seeded, "Thad").summary()["entries"] == 3

        good = urllib.parse.urlencode({
            "job": "THF", "description": "keep me", "at": "2026-12-02T10:00", "next": "/"
        }).encode()
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/start", data=good,
            headers={"X-timr-ajax": "1", "Cookie": "timr_user=Thad"})
        with urllib.request.urlopen(req) as resp:
            assert json.loads(resp.read())["ok"] is True
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_ajax_bill_selected_returns_new_bill_url(seeded):
    from timr.writes_billing import save_client
    save_client(seeded, "THF", {"prefixes": ["THF"], "rate": 100})
    app = App(Timer(seeded))
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(app))
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        data = urllib.parse.urlencode({"refs": "e1"}).encode()
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/bills/new", data=data,
            headers={"X-timr-ajax": "1", "Cookie": "timr_user=Thad"})
        with urllib.request.urlopen(req) as resp:
            body = json.loads(resp.read())
        assert body["ok"] is True and body["url"].startswith("/bills/")
        assert app.timer.bill(body["url"].rsplit("/", 2)[-2])["entries"] == [1]
    finally:
        httpd.shutdown()
        httpd.server_close()
