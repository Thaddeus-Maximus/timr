from datetime import datetime

import pytest

from timr.api import Timer
from timr.writes import WriteError, add, edit, mark, parse_ref, start, stop


def test_start_stop(root):
    ref, line = start(root, "Thad", "THF", "reviewed the lease",
                      at=datetime(2026, 12, 2, 9, 0), now=datetime(2026, 12, 2, 9, 0))
    assert (ref, line) == ("Thad.md:1", 1)
    assert Timer(root, "Thad").open_entry()["job"] == "THF"
    e = stop(root, "Thad", at=datetime(2026, 12, 2, 10, 30), now=datetime(2026, 12, 2, 10, 30))
    assert e.minutes() == 90
    assert Timer(root, "Thad").open_entry() is None


def test_people_have_separate_timers(root):
    start(root, "Thad", "THF", "one", at=datetime(2026, 12, 2, 9, 0), now=datetime(2026, 12, 2, 9, 0))
    start(root, "Noah", "SC", "two", at=datetime(2026, 12, 2, 9, 0), now=datetime(2026, 12, 2, 9, 0))
    assert Timer(root, "Thad").open_entry()["job"] == "THF"
    assert Timer(root, "Noah").open_entry()["job"] == "SC"
    with pytest.raises(WriteError, match="timer running"):
        start(root, "Thad", "OTHER", "three")


def test_cannot_stop_when_none(root):
    with pytest.raises(WriteError, match="no timer"):
        stop(root, "Thad")


def test_stop_before_start_is_refused(root):
    start(root, "Thad", "THF", "one", at=datetime(2026, 12, 2, 9, 0), now=datetime(2026, 12, 2, 9, 0))
    with pytest.raises(WriteError, match="before the start"):
        stop(root, "Thad", at=datetime(2026, 12, 2, 8, 0), now=datetime(2026, 12, 2, 10, 0))


def test_mark_and_edit(seeded):
    e = mark(seeded, "Thad", "Thad.md:1", "billed")
    assert e.status == "billed"
    assert "#billed" in (seeded / "Thad.md").read_text(encoding="utf-8")
    e = edit(seeded, "Thad", "Thad.md:1", job="THF/SSACT", description="changed", status="ate")
    assert e.job == "THF/SSACT" and e.description == "changed" and e.status == "ate"
    e = mark(seeded, "Thad", "Thad.md:1", "pending")
    assert e.status == "pending"
    assert "#billed" not in (seeded / "Thad.md").read_text(encoding="utf-8").splitlines()[0]


def test_edit_end_blank_makes_running(seeded):
    e = edit(seeded, "Thad", "Thad.md:1", end="")
    assert e.open


def test_add_backdated(seeded):
    ref, _ = add(seeded, "Thad", "THF/NEW", "manual", "2026-11-30 09:00", "2026-11-30 10:00",
                 "billed", now=datetime(2026, 12, 2, 12, 0))
    assert ref == "Thad.md:4"
    e = Timer(seeded, "Thad").entry(ref)
    assert e["job"] == "THF/NEW" and e["status"] == "billed" and e["minutes"] == 60


def test_refs(seeded):
    path, user, line = parse_ref(seeded, "1", "Noah")
    assert (path.name, user, line) == ("Noah.md", "Noah", 1)
    path, user, line = parse_ref(seeded, "Thad.md:2")
    assert (path.name, user, line) == ("Thad.md", "Thad", 2)
    with pytest.raises(WriteError):
        parse_ref(seeded, "other.md:1")
    with pytest.raises(WriteError):
        parse_ref(seeded, "Thad.md:99")
