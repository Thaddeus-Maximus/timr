import json

import pytest

from timr.api import Timer
from timr.server import App, Form, Redirect


def _app(root):
    return App(Timer(root))


def test_picker_and_pages(seeded):
    app = _app(seeded)
    picker = app.dispatch("GET", "/", {}, Form({}), {}, user=None)
    assert "Who's working?" in picker and "Thad" in picker and "Noah" in picker

    home = app.dispatch("GET", "/", {}, Form({}), {}, user="Thad")
    assert "Start tracking" in home and "Thad" in home
    entries = app.dispatch("GET", "/entries", {}, Form({}), {}, user="Thad")
    assert "By day" in entries and "By job" in entries
    edit = app.dispatch("GET", "/edit/1", {}, Form({}), {}, user="Thad")
    assert "Edit Thad.md:1" in edit
    lint = app.dispatch("GET", "/lint", {}, Form({}), {}, user="Thad")
    assert "Lint" in lint


def test_pages_require_a_person(seeded):
    with pytest.raises(Redirect) as exc:
        _app(seeded).dispatch("GET", "/entries", {}, Form({}), {}, user=None)
    assert exc.value.url == "/people"


def test_start_stop_and_mark_routes(root):
    app = _app(root)
    with pytest.raises(Redirect):
        app.dispatch("POST", "/start", {}, Form({
            "job": ["THF"], "description": ["web work"], "next": ["/"]}), {}, user="Thad")
    # the same app instance sees its own write immediately
    assert app.timer.for_user("Thad").open_entry()["job"] == "THF"
    assert app.timer.for_user("Noah").open_entry() is None

    with pytest.raises(Redirect):
        app.dispatch("POST", "/mark", {}, Form({
            "ref": ["Thad.md:1"], "status": ["billed"], "next": ["/"]}), {}, user="Thad")
    assert Timer(root, "Thad").entry("Thad.md:1")["status"] == "billed"

    with pytest.raises(Redirect):
        app.dispatch("POST", "/stop", {}, Form({"next": ["/"]}), {}, user="Thad")
    assert Timer(root, "Thad").open_entry() is None


def test_api_status(root):
    ctype, body = _app(root).dispatch("GET", "/api/status", {}, Form({}), {}, user="Thad")
    data = json.loads(body)
    assert ctype == "application/json"
    assert data["user"] == "Thad" and data["open"] is None
    assert data["people"] == ["Noah", "Thad"]


def test_unknown_route(seeded):
    from timr.server import NotFound
    with pytest.raises(NotFound):
        _app(seeded).dispatch("GET", "/nope", {}, Form({}), {}, user="Thad")
