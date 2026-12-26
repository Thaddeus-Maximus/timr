import json
from datetime import datetime

import pytest

from timr import config
from timr.api import Timer
from timr.server import App, Form, Redirect
from timr.writes import start, stop


def _app(root):
    return App(Timer(root))


def test_picker_and_pages(seeded):
    app = _app(seeded)
    picker = app.dispatch("GET", "/", {}, Form({}), {}, user=None)
    assert "Who's working?" in picker and "Thad" in picker and "Noah" in picker

    home = app.dispatch("GET", "/", {}, Form({}), {}, user="Thad")
    assert "Add another" in home and "Thad" in home
    assert "heatmap" in home and 'data-tab="mileage"' in home and 'data-tab="items"' in home
    assert 'name="refs"' not in home

    records = app.dispatch("GET", "/records", {}, Form({}), {}, user="Thad")
    assert "Records" in records and 'name="refs" value="e1"' in records
    assert "Bill selected" in records
    edit = app.dispatch("GET", "/edit/1", {}, Form({}), {}, user="Thad")
    assert "Edit e1" in edit
    lint = app.dispatch("GET", "/lint", {}, Form({}), {})
    assert "Lint" in lint


def test_home_includes_items_and_no_quick_mark_buttons(seeded):
    from timr.writes_billing import create_item
    ref, _ = create_item(seeded, {"date": "2026-12-01", "description": "Bolts",
                                  "client": "THF", "amount": 12})
    app = _app(seeded)
    home = app.dispatch("GET", "/", {}, Form({}), {}, user="Thad")
    assert ref not in home and "Mark billed" not in home
    records = app.dispatch("GET", "/records", {}, Form({}), {}, user="Thad")
    assert ref in records and "Hours" in records and "Item" in records
    assert "Mark billed" not in records


def test_start_stop_and_mark_routes(root):
    app = _app(root)
    with pytest.raises(Redirect):
        app.dispatch("POST", "/start", {}, Form({
            "job": ["THF"], "description": ["web work"], "next": ["/"]}), {}, user="Thad")
    assert app.timer.for_user("Thad").open_entry()["job"] == "THF"
    with pytest.raises(Redirect):
        app.dispatch("POST", "/mark", {}, Form({
            "ref": ["e1"], "status": ["billed"], "next": ["/"]}), {}, user="Thad")
    assert Timer(root).entry("e1")["status"] == "billed"
    with pytest.raises(Redirect):
        app.dispatch("POST", "/stop", {}, Form({"next": ["/"], "ref": ["e1"]}), {}, user="Thad")
    assert Timer(root).entry("e1")["end"] is not None


def test_entries_colors_sort_and_bulk(seeded):
    (seeded / "timr.yaml").write_text(
        "colors:\n  - match: '^THF'\n    color: blue\n  - match: '^SC$'\n    color: red\n",
        encoding="utf-8")
    app = _app(seeded)
    html = app.dispatch("GET", "/entries", {"sort": "job", "dir": "desc"}, Form({}), {},
                        user="Thad")
    assert 'style="color:#1f64c8;' in html
    assert 'data-sort-table' in html and 'data-sortkey="job"' in html
    assert 'name="refs" value="e1"' in html
    assert "Bill selected" in html


def test_stop_at_and_description(root):
    app = _app(root)
    start(root, "Thad", "THF", "original", at=datetime(2026, 12, 1, 9, 0))
    with pytest.raises(Redirect):
        app.dispatch("POST", "/stop", {}, Form({
            "ref": ["e1"], "at": ["2026-12-01T10:30"],
            "description": ["rewritten"], "next": ["/"]}), {}, user="Thad")
    e = Timer(root).entry("e1")
    assert e["end"] == "2026-12-01T10:30" and e["description"] == "rewritten"


def test_delete_entry(root):
    app = _app(root)
    start(root, "Thad", "THF", "temp", at=datetime(2026, 12, 1, 9, 0))
    with pytest.raises(Redirect):
        app.dispatch("POST", "/edit/1/delete", {}, Form({}), {}, user="Thad")
    assert Timer(root).entry("e1") is None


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
    assert cfg.business()["name"] == "Me"


def test_records_default_latest_first(seeded):
    from timr.writes_billing import create_item
    app = _app(seeded)
    item_ref, _ = create_item(seeded, {"date": "2026-12-10", "description": "New bolts",
                                       "client": "THF", "amount": 5})
    html = app.dispatch("GET", "/records", {}, Form({}), {}, user="Thad")
    assert html.index(f'value="{item_ref}"') < html.index('value="e3"') < html.index('value="e1"')
    assert 'data-default-desc="1"' in html


def test_records_uses_sortable_date_keys(seeded):
    app = _app(seeded)
    html = app.dispatch("GET", "/records", {}, Form({}), {}, user="Thad")
    assert 'data-sort="2026-12-01T09:00"' in html
    assert 'data-sort="2026DEC01"' not in html


def test_can_add_timer_while_trip_is_running(root):
    from timr.writes_mileage import create_trip
    app = _app(root)
    start(root, "Thad", "THF", "first", at=datetime(2026, 12, 1, 9, 0))
    trip_ref, _ = create_trip(root, {"date": "2026-12-01", "vehicle": "truck",
                                     "start_miles": 1000, "start_time": "09:00",
                                     "client": "THF", "description": "driving"})
    home = app.dispatch("GET", "/", {}, Form({}), {}, user="Thad")
    assert "Add another" in home and 'data-tab="hours"' in home and trip_ref in home
    with pytest.raises(Redirect):
        app.dispatch("POST", "/start", {}, Form({
            "job": ["SC"], "description": ["second"], "next": ["/"]}), {}, user="Thad")
    assert len(Timer(root, "Thad").open_entries()) == 2
    assert len(Timer(root).open_trips()) == 1


def test_backup_import_reopens_live_database(seeded, tmp_path):
    from timr import backup
    archive = tmp_path / "backup.zip"
    backup.export_zip(seeded, archive)
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    (fresh / "timr.yaml").write_text("user: Thad\n", encoding="utf-8")
    app = _app(fresh)
    assert app.timer.summary()["entries"] == 0
    with pytest.raises(Redirect):
        app.dispatch("POST", "/backup/import", {},
                     Form({"mode": ["overwrite"], "next": ["/"]}),
                     {"zip": ("backup.zip", archive.read_bytes())})
    assert app.timer.summary()["entries"] == 4
    assert app.timer.for_user("Thad").summary()["entries"] == 3
    assert len(app.timer.bills("all")) == 0


def test_api_status(root):
    app = _app(root)
    start(root, "Thad", "THF", "running", at=datetime(2026, 12, 1, 9, 0))
    ctype, body = app.dispatch("GET", "/api/status", {}, Form({}), {}, user="Thad")
    data = json.loads(body)
    assert ctype == "application/json"
    assert data["open"]["job"] == "THF"
    assert data["people"] == ["Thad"]
