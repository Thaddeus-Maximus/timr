import pytest

from timr import billing
from timr.api import Timer
from timr.writes_billing import save_client


def test_summary_and_totals(seeded):
    t = Timer(seeded, "Thad")
    s = t.summary()
    assert s["entries"] == 3
    assert s["total"] == "2h 30m"
    assert s["billed"] == "1h"
    assert s["ate"] == "30m"
    assert s["pending"] == "1h"

    totals = {r["job"]: r["minutes"] for r in t.totals()}
    assert totals["THF"] == pytest.approx(120)
    assert totals["THF/SSACT"] == 60
    assert totals["OTHER"] == 30

    days = {d["label"]: d["minutes"] for d in t.by_day()}
    assert days == {"2026DEC01": 120, "2026DEC02": 30}
    assert t.jobs() == ["OTHER", "THF/SSACT", "THF"]
    assert t.entry("e1")["job"] == "THF"


def test_people_are_separate(seeded):
    assert Timer(seeded).users() == ["Noah", "Thad"]
    thad, noah = Timer(seeded, "Thad"), Timer(seeded, "Noah")
    assert thad.summary()["entries"] == 3
    assert noah.summary()["entries"] == 1
    assert noah.entries()[0]["user"] == "Noah"
    assert thad.summary_text().startswith("Thad:")


def test_filters_and_recent(seeded):
    t = Timer(seeded, "Thad")
    assert len(t.entries(status="billed")) == 1
    assert len(t.entries(job="THF")) == 2
    assert t.recent(1)[0]["job"] == "OTHER"


def test_search_and_sort(seeded):
    t = Timer(seeded, "Thad")
    assert [e["job"] for e in t.entries(q="subactor")] == ["THF/SSACT"]
    assert [e["job"] for e in t.entries(q="THF")] == ["THF", "THF/SSACT"]
    assert [e["job"] for e in t.entries(sort="job", desc=True)] == ["THF/SSACT", "THF", "OTHER"]
    assert t.entries(sort="duration", desc=True)[0]["job"] == "THF"


def test_activity_heatmap(seeded):
    grid = Timer(seeded, "Thad").activity()
    assert len(grid) == 52 and all(len(week) == 7 for week in grid)
    cells = [c for week in grid for c in week]
    day = next(c for c in cells if c["label"] == "2026DEC01")
    assert day["hours"] == pytest.approx(2) and day["level"] == 1


def test_activity_blends_job_colors(root):
    from timr import config
    (root / "timr.yaml").write_text(
        "colors:\n  - match: '^THF'\n    color: blue\n  - match: '^SC$'\n    color: red\n",
        encoding="utf-8")
    from timr.writes import add
    add(root, "Thad", "THF", "design", "2026-12-01 09:00", "2026-12-01 10:00")
    add(root, "Thad", "SC", "shop", "2026-12-01 10:00", "2026-12-01 11:00")
    cell = next(c for week in Timer(root, "Thad").activity() for c in week
                if c["label"] == "2026DEC01")
    assert cell["hours"] == pytest.approx(2) and cell["color"].startswith("rgb(")
    r, g, b = (int(v) for v in cell["color"][4:-1].split(","))
    assert r != g != b


def test_bills_sort_active_first(root):
    for number, status in (("INV-0001", "paid"), ("INV-0002", "draft"),
                           ("INV-0003", "void"), ("INV-0004", "sent")):
        save_client(root, "THF", {"prefixes": ["THF"]})
        from timr.db import Database
        Database(root).execute(
            "INSERT INTO bills (number, client, project, status, issued, due, terms, "
            "client_snapshot, sender_snapshot, notes) VALUES (?,?,'',?,?,?,?,?,?,?)",
            number, "THF", status, "2026DEC01", "2026DEC31", "net30", "{}", "{}", "")
    t = Timer(root)
    assert [b["number"] for b in t.bills("all")] == ["INV-0004", "INV-0002",
                                                     "INV-0003", "INV-0001"]
    assert [b["number"] for b in t.bills()] == ["INV-0004", "INV-0002"]


def test_open_entry_and_warnings(root):
    from timr.writes import start
    start(root, "Thad", "THF", "running", at="2026-12-02 09:00")
    t = Timer(root, "Thad")
    assert t.open_entry()["description"] == "running"
    assert Timer(root, "Noah").open_entry() is None
    assert t.summary()["open"] == 1


def test_rounding_is_display_only(root):
    from timr import config
    from timr.writes import add
    (root / "timr.yaml").write_text("round: 15\n", encoding="utf-8")
    add(root, "Thad", "THF", "short", "2026-12-02 09:00", "2026-12-02 09:07")
    t = Timer(root, "Thad")
    assert t.entries()[0]["minutes"] == 7
    assert t.entries()[0]["duration"] == "15m"
