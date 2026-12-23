from datetime import datetime

import pytest

from timr.writes import WriteError, start, stop
from timr.when import parse_when


def test_strict_parse_when():
    now = datetime(2026, 12, 2, 15, 0)
    assert parse_when("now", now) == now
    assert parse_when("09:30", now) == datetime(2026, 12, 2, 9, 30)
    assert parse_when("yesterday 9am", now) == datetime(2026, 12, 1, 9, 0)
    assert parse_when("tomorrow 5pm", now) == datetime(2026, 12, 3, 17, 0)
    assert parse_when("2026-12-01 10:30", now) == datetime(2026, 12, 1, 10, 30)
    assert parse_when("2026-12-01T10:30", now) == datetime(2026, 12, 1, 10, 30)
    assert parse_when("2026DEC01 10:30", now) == datetime(2026, 12, 1, 10, 30)
    assert parse_when("2026-12-01", now) == datetime(2026, 12, 1, 15, 0)  # date only -> now's clock


@pytest.mark.parametrize("text", ["", "nonsense", "2026-13-01 09:00", "25:00", "12:60",
                                  "tomorrow at lunch", "2026-12-01 99:00"])
def test_bad_time_is_rejected(text):
    assert parse_when(text) is None


def test_bad_start_time_is_never_silently_ignored(root):
    with pytest.raises(WriteError, match="start time"):
        start(root, "Thad", "THF", "work", at="not a time")
    assert start(root, "Thad", "THF", "work", at="2026-12-02 09:00")[0] == "e1"
    with pytest.raises(WriteError, match="stop time"):
        stop(root, "Thad", at="also bad")
    assert stop(root, "Thad", at="2026-12-02T10:30",
                now=datetime(2026, 12, 2, 12, 0))["end"] == "2026-12-02T10:30"
