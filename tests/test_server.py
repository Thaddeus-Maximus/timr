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
    assert "Hours &amp; items" in home and 'name="refs" value="Thad.md:1"' in home
    assert 'id="stop-fields"' in home and 'formaction="/add"' in home
    entries = app.dispatch("GET", "/entries", {}, Form({}), {}, user="Thad")
    assert "By day" in entries and "By job" in entries
    edit = app.dispatch("GET", "/edit/1", {}, Form({}), {}, user="Thad")
    assert "Edit Thad.md:1" in edit
    lint = app.dispatch("GET", "/lint", {}, Form({}), {}, user="Thad")
    assert "Lint" in lint


def test_home_includes_items_and_no_quick_mark_buttons(seeded):
    from timr.writes_billing import create_item
    create_item(seeded, {"date": "2026-12-01", "description": "Bolts",
                         "client": "THF", "amount": 12})
    app = _app(seeded)
    home = app.dispatch("GET", "/", {}, Form({}), {}, user="Thad")
    assert "items/2026-12-01-bolts.md" in home and ">Item<" in home
    assert "Bill selected" in home
    entries = app.dispatch("GET", "/entries", {}, Form({}), {}, user="Thad")
    items = app.dispatch("GET", "/items", {}, Form({}), {})
    assert "Mark billed" not in entries and "Mark billed" not in items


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


def test_entries_colors_sort_and_bulk(seeded):
    (seeded / "timr.yaml").write_text(
        "colors:\n  - match: '^THF'\n    color: blue\n  - match: '^SC$'\n    color: red\n",
        encoding="utf-8")
    app = _app(seeded)
    html = app.dispatch("GET", "/entries", {"sort": "job", "dir": "desc"}, Form({}), {},
                        user="Thad")
    assert 'style="color:#1f64c8;' in html
    assert 'data-sort-table' in html and 'data-sortkey="job"' in html
    assert 'name="refs" value="Thad.md:1"' in html
    assert "Bill selected" in html

    with pytest.raises(Redirect):
        app.dispatch("POST", "/bulk-mark", {}, Form({
            "refs": ["Thad.md:1", "Thad.md:3"], "status": ["billed"], "next": ["/"]}), {},
            user="Thad")
    assert Timer(seeded, "Thad").entry("Thad.md:1")["status"] == "billed"
    assert Timer(seeded, "Thad").entry("Thad.md:3")["status"] == "billed"

    from timr.writes import WriteError
    with pytest.raises(WriteError, match="another person"):
        app.dispatch("POST", "/bulk-mark", {}, Form({
            "refs": ["Noah.md:1"], "status": ["billed"]}), {}, user="Thad")


def test_record_event_route(root):
    app = _app(root)
    # the web form sends its start time as `at`
    with pytest.raises(Redirect):
        app.dispatch("POST", "/add", {}, Form({
            "job": ["THF"], "description": ["manual"], "at": ["2020-01-01 09:00"],
            "end": ["2020-01-01 10:00"], "next": ["/"]}), {}, user="Thad")
    e = Timer(root, "Thad").entry("Thad.md:1")
    assert e["job"] == "THF" and e["description"] == "manual" and e["minutes"] == 60
    # `start` is accepted too, for API callers
    with pytest.raises(Redirect):
        app.dispatch("POST", "/add", {}, Form({
            "job": ["SC"], "start": ["2020-01-02 09:00"], "end": ["2020-01-02 10:00"]}),
            {}, user="Thad")
    assert Timer(root, "Thad").entry("Thad.md:2")["job"] == "SC"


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


def test_backup_page_export_and_import(seeded, tmp_path):
    import io
    import zipfile

    from timr.writes import WriteError

    app = _app(seeded)
    page = app.dispatch("GET", "/backup", {}, Form({}), {})
    assert "Download .zip" in page and "Import backup" in page

    out = app.dispatch("GET", "/backup/export", {}, Form({}), {})
    assert out[0] == "file" and out[2] is True
    assert out[1].exists() and out[3]["Content-Disposition"].startswith("attachment")
    with zipfile.ZipFile(out[1]) as z:
        assert "Thad.md" in z.namelist() and "timr-backup.json" in z.namelist()
    out[1].unlink()

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("timr-backup.json", "{}")
        z.writestr("Thad.md", "@2026-12-09 09:00-10:00 NEW - from backup\n")
    with pytest.raises(Redirect) as exc:
        app.dispatch("POST", "/backup/import", {}, Form({"mode": ["overwrite"]}),
                     {"zip": ("b.zip", buf.getvalue())})
    assert exc.value.url.startswith("/backup?imported=1")
    assert "NEW" in (seeded / "Thad.md").read_text(encoding="utf-8")
    assert "Imported:" in app.dispatch("GET", "/backup", {"imported": "1", "added": "1",
                                                         "updated": "0", "skipped": "0",
                                                         "rejected": "0"}, Form({}), {})

    with pytest.raises(WriteError, match=".zip"):
        app.dispatch("POST", "/backup/import", {}, Form({}),
                     {"zip": ("b.txt", b"not a zip")})
