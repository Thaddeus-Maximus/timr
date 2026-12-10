from timr import billing
from timr.api import Timer


def test_summary_and_totals(seeded):
    t = Timer(seeded, "Thad")
    s = t.summary()
    assert s["entries"] == 3
    assert s["total"] == "2h 30m"
    assert s["billed"] == "1h"
    assert s["ate"] == "30m"
    assert s["pending"] == "1h"

    totals = {r["job"]: r["minutes"] for r in t.totals()}
    assert totals["THF"] == 120          # child rolls up into the parent
    assert totals["THF/SSACT"] == 60
    assert totals["OTHER"] == 30

    days = {d["day"]: d["minutes"] for d in t.by_day()}
    assert days == {"2026-12-01": 120, "2026-12-02": 30}
    assert t.jobs() == ["OTHER", "THF/SSACT", "THF"]   # most recently used first
    assert t.entry("Thad.md:1")["job"] == "THF"


def test_people_are_separate(seeded):
    assert Timer(seeded).users() == ["Noah", "Thad"]
    thad = Timer(seeded, "Thad")
    noah = thad.for_user("Noah")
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
    assert [e["job"] for e in t.entries(sort="duration", desc=True)] == ["THF", "THF/SSACT", "OTHER"]


def test_activity_heatmap(seeded):
    grid = Timer(seeded, "Thad").activity()
    assert len(grid) == 26 and all(len(week) == 7 for week in grid)
    cells = [c for week in grid for c in week]
    day = next(c for c in cells if c["label"] == "2026DEC01")
    assert day["hours"] == 2 and day["level"] == 1


def test_activity_blends_job_colors(root):
    (root / "timr.yaml").write_text(
        "colors:\n  - match: '^THF'\n    color: blue\n  - match: '^SC$'\n    color: red\n",
        encoding="utf-8")
    (root / "Thad.md").write_text(
        "@2026DEC01 09:00-10:00 THF - design\n"
        "@2026DEC01 10:00-11:00 SC - shop\n", encoding="utf-8")
    cell = next(c for week in Timer(root, "Thad").activity() for c in week
                if c["label"] == "2026DEC01")
    assert cell["hours"] == 2 and cell["color"].startswith("rgb(")
    r, g, b = (int(v) for v in cell["color"][4:-1].split(","))
    assert r != g != b          # a blend, not a single flat hue


def test_bills_sort_active_first(root):
    for number, status in (("INV-0001", "paid"), ("INV-0002", "draft"),
                           ("INV-0003", "void"), ("INV-0004", "sent")):
        billing.save_bill(root, number, {"number": number, "client": "THF", "status": status})
    t = Timer(root)
    assert [b["number"] for b in t.bills("all")] == ["INV-0004", "INV-0002",
                                                     "INV-0003", "INV-0001"]
    assert [b["number"] for b in t.bills()] == ["INV-0004", "INV-0002"]


def test_open_entry_and_warnings(root):
    (root / "Thad.md").write_text(
        "@2026-12-02 09:00- THF - running\n"
        "@2026-12-02 09:00-99:00 THF - broken\n", encoding="utf-8")
    t = Timer(root, "Thad")
    assert t.open_entry()["description"] == "running"
    assert any(w["code"] == "bad-time" and w["path"] == "Thad.md" for w in t.warnings())
    assert "1 running" in t.summary_text()
    assert Timer(root, "Noah").open_entry() is None


def test_rounding_is_display_only(root):
    (root / "timr.yaml").write_text("round: 15\n", encoding="utf-8")
    (root / "Thad.md").write_text("@2026-12-02 09:00-09:07 THF - short\n", encoding="utf-8")
    t = Timer(root, "Thad")
    assert t.entries()[0]["minutes"] == 7
    assert t.entries()[0]["duration"] == "15m"
