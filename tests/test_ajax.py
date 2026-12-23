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
