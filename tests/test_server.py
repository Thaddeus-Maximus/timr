import json
from datetime import datetime

import pytest

from timr import config
from timr.api import Timer
from timr.server import App, Form, Redirect


def _app(root):
    return App(Timer(root))


def test_picker_and_pages(seeded):
    app = _app(seeded)
    picker = app.dispatch("GET", "/", {}, Form({}), {}, user=None)
    assert "Who's working?" in picker and "Thad" in picker and "Noah" in picker

    home = app.dispatch("GET", "/", {}, Form({}), {}, user="Thad")
    assert "Record something" in home and "Thad" in home
    assert 'data-tab="mileage"' in home and 'data-tab="items"' in home
    assert "Hours &amp; items" in home and 'name="refs" value="Thad.md:1"' in home
    assert 'id="stop-fields"' in home and 'formaction="/add"' in home
    assert 'class="legend"' not in home and "THF" in home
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
    assert "items/2026DEC01-bolts.md" in home and "data-href=" in home
    assert ">Item<" not in home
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


def test_stop_at_text_and_description(root):
    from timr.writes import start
    app = _app(root)
    start(root, "Thad", "THF", "original",
          at=datetime(2026, 12, 1, 9, 0), now=datetime(2026, 12, 1, 9, 0))
    with pytest.raises(Redirect):
        app.dispatch("POST", "/stop", {}, Form({
            "at": ["2026-12-01 10:30"], "description": ["rewritten"], "next": ["/"]}), {},
            user="Thad")
    e = Timer(root, "Thad").entry("Thad.md:1")
    assert e["end"] == "2026-12-01T10:30"
    assert e["description"] == "rewritten"


def test_stop_at_mobile_picker(root):
    from timr.writes import start
    app = _app(root)
    start(root, "Thad", "THF", "work",
          at=datetime(2026, 12, 1, 9, 0), now=datetime(2026, 12, 1, 9, 0))
    with pytest.raises(Redirect):
        app.dispatch("POST", "/stop", {}, Form({
            "at_picker": ["2026-12-01T11:15"], "next": ["/"]}), {}, user="Thad")
    assert Timer(root, "Thad").entry("Thad.md:1")["end"] == "2026-12-01T11:15"


def test_delete_entry(root):
    from datetime import datetime
    from timr.writes import start
    app = _app(root)
    start(root, "Thad", "THF", "temp",
          at=datetime(2026, 12, 1, 9, 0), now=datetime(2026, 12, 1, 9, 0))
    with pytest.raises(Redirect):
        app.dispatch("POST", "/edit/1/delete", {}, Form({}), {}, user="Thad")
    assert Timer(root, "Thad").entry("Thad.md:1") is None


def test_settings_page_and_save(root):
    app = _app(root)
    html = app.dispatch("GET", "/settings", {}, Form({}), {})
    assert "Job code colors" in html and "Invoice number format" in html
    assert "Download a backup" in html
    with pytest.raises(Redirect):
        app.dispatch("POST", "/settings", {}, Form({
            "timezone": ["UTC"], "round": ["15m"], "user": ["Thad"],
            "default_terms": ["net45"], "invoice_format": ["HE-{seq:04d}"],
            "invoice_start": ["7"], "default_markup": ["5"],
            "business_name": ["Me"], "business_address": ["1 Main St"],
            "color_match": ["^THF", "^SC$"],
            "color_value": ["brown", "#123456"]}), {})
    cfg = config.load(root)
    assert cfg.get("timezone") == "UTC" and cfg.rounding == 15
    assert cfg.invoice_format == "HE-{seq:04d}" and cfg.invoice_start() == 7
    assert cfg.job_color("THF/SSACT") == "#3d2e17"
    assert cfg.job_color("SC") == "#123456"
    assert cfg.business()["name"] == "Me"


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
