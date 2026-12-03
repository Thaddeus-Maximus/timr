from datetime import date, datetime, time

from timr.parse import format_line, parse_line, parse_text, parse_when


def test_parse_entry():
    e, ws = parse_line("@2026-12-02 09:00-11:30 THF/SSACT - reviewed the lease #billed",
                       "Thad.md", 1, "Thad")
    assert not ws
    assert e.user == "Thad" and e.path == "Thad.md"
    assert e.job == "THF/SSACT"
    assert e.status == "billed"
    assert e.description == "reviewed the lease"
    assert e.minutes() == 150
    assert e.ref == "Thad.md:1"


def test_running_entry():
    e, ws = parse_line("@2026-12-02 09:00- THF - follow-up", "Noah.md", 4, "Noah")
    assert not ws
    assert e.open and e.end is None
    assert e.minutes() is None
    assert e.duration() == "running"


def test_pending_and_nested_code():
    e, _ = parse_line("@2026-12-02 09:00-09:15 THF/SSACT more work", "Thad.md", 1, "Thad")
    assert e.status == "pending"
    assert e.job == "THF/SSACT"
    assert e.description == "more work"


def test_bad_lines_are_warnings_and_rest_still_loads():
    entries, warnings = parse_text(
        "# a heading\n"
        "not an entry\n"
        "@2026-12-02 09:00-99:99 THF - nope\n"
        "@2026-12-02 09:00-09:30 THF - fine\n", "Thad.md", "Thad")
    assert len(entries) == 1
    assert entries[0].job == "THF"
    assert all(w.path == "Thad.md" for w in warnings)
    assert any(w.code == "bad-time" for w in warnings)


def test_overnight_entry():
    e, _ = parse_line("@2026-12-02 23:00-01:00 THF - night shift", "Thad.md", 1, "Thad")
    assert e.end.date() == date(2026, 12, 3)
    assert e.minutes() == 120


def test_both_status_tags_warn():
    e, ws = parse_line("@2026-12-02 09:00-10:00 THF - x #billed #ate", "Thad.md", 1, "Thad")
    assert e.status == "billed"
    assert "billed" not in e.description and "ate" not in e.description
    assert any(w.code == "both-status" for w in ws)


def test_bill_marker_in_file():
    line = "@2026-12-02 09:00-10:00 THF - work #billed [bill: INV-2000]"
    e, ws = parse_line(line, "Thad.md", 1, "Thad")
    assert not ws
    assert e.bill == "INV-2000" and e.status == "billed"
    assert e.description == "work"
    assert format_line(e.day, time(9, 0), time(10, 0), "THF", "work",
                       "billed", "INV-2000") == line


def test_format_roundtrip():
    line = format_line(date(2026, 12, 2), time(9, 0), time(11, 30), "THF/SSACT",
                       "reviewed the lease", "ate")
    e, ws = parse_line(line, "Thad.md", 1, "Thad")
    assert not ws
    assert e.job == "THF/SSACT"
    assert e.description == "reviewed the lease"
    assert e.status == "ate"
    assert e.minutes() == 150


def test_parse_when_relative_and_clock_only():
    now = datetime(2026, 12, 2, 15, 0)
    assert parse_when("yesterday 9am", now) == datetime(2026, 12, 1, 9, 0)
    assert parse_when("09:30", now) == datetime(2026, 12, 2, 9, 30)
    assert parse_when("2026-12-04 08:15", now) == datetime(2026, 12, 4, 8, 15)
