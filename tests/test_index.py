from datetime import date, datetime

from timr.index import Index
from timr.model import Entry


def test_rebuild_tolerates_a_stale_duplicate_row(root):
    idx = Index(root)
    e = Entry("Thad", "Thad.md", 1, date(2026, 1, 1),
              datetime(2026, 1, 1, 9, 0), datetime(2026, 1, 1, 10, 0),
              "SC", "work", "pending", "@2026-01-01 09:00-10:00 SC")
    # two cached paths claiming the same (user, line) used to crash on INSERT
    idx.cache = {"Thad.md": ((1.0, 1), [e], []), "stale.md": ((1.0, 1), [e], [])}
    idx._rebuild()
    assert idx.q1("SELECT count(*) FROM entries") == 1


def test_two_indexes_can_refresh_the_same_file(root):
    (root / "Thad.md").write_text("@2026-01-01 09:00-10:00 SC - work\n", encoding="utf-8")
    a, b = Index(root), Index(root)
    a.refresh()
    b.refresh()
    a.refresh()
    assert a.q1("SELECT count(*) FROM entries") == 1
