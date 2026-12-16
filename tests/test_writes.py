from datetime import datetime

import pytest

from timr.api import Timer
from timr.writes import WriteError, add, delete, edit, mark, start, stop


def test_start_stop(root):
    ref, ident = start(root, "Thad", "THF", "reviewed the lease",
                       at=datetime(2026, 12, 2, 9, 0), now=datetime(2026, 12, 2, 9, 0))
    assert (ref, ident) == ("e1", 1)
    assert Timer(root, "Thad").open_entry()["job"] == "THF"
    e = stop(root, "Thad", at=datetime(2026, 12, 2, 10, 30), now=datetime(2026, 12, 2, 10, 30))
    assert e["duration"] == "1h 30m"
    assert Timer(root, "Thad").open_entry() is None


def test_multiple_open_timers(root):
    start(root, "Thad", "THF", "one", at=datetime(2026, 12, 2, 9, 0))
    start(root, "Thad", "SC", "two", at=datetime(2026, 12, 2, 9, 0))
    t = Timer(root, "Thad")
    assert len(t.open_entries()) == 2
    stop(root, "Thad", ref="e1", at=datetime(2026, 12, 2, 10, 0))
    assert [e["ref"] for e in t.open_entries()] == ["e2"]


def test_stop_before_start_is_refused(root):
    start(root, "Thad", "THF", "one", at=datetime(2026, 12, 2, 9, 0))
    with pytest.raises(WriteError, match="before the start"):
        stop(root, "Thad", at=datetime(2026, 12, 2, 8, 0), now=datetime(2026, 12, 2, 10, 0))


def test_mark_and_edit(seeded):
    e = mark(seeded, "Thad", "e1", "billed")
    assert e["status"] == "billed"
    e = edit(seeded, "Thad", "e1", job="THF/SSACT", description="changed", status="ate")
    assert e["job"] == "THF/SSACT" and e["description"] == "changed" and e["status"] == "ate"
    e = mark(seeded, "Thad", "e1", "pending")
    assert e["status"] == "pending"


def test_delete_entry(seeded):
    delete(seeded, "Thad", "e1")
    assert Timer(seeded, "Thad").entry("e1") is None


def test_add_backdated(seeded):
    ref, ident = add(seeded, "Thad", "THF/NEW", "manual", "2020-01-01 09:00",
                     "2020-01-01 10:00", "billed", now=datetime(2026, 12, 2, 12, 0))
    assert (ref, ident) == ("e5", 5)
    e = Timer(seeded, "Thad").entry(ref)
    assert e["job"] == "THF/NEW" and e["status"] == "billed" and e["minutes"] == 60


def test_bad_refs(root):
    from timr.api import parse_ref
    assert parse_ref("i3") == ("item", 3)
    assert parse_ref("m2") == ("trip", 2)
    with pytest.raises(ValueError):
        parse_ref("Thad.md:1")
