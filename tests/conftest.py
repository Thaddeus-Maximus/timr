from pathlib import Path

import pytest

from timr.db import Database
from timr.writes import add


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "timr.yaml").write_text(
        "timezone: America/Chicago\nround: none\nuser: Thad\n", encoding="utf-8")
    Database(tmp_path)
    return tmp_path


@pytest.fixture
def seeded(root: Path) -> Path:
    add(root, "Thad", "THF", "reviewed the lease",
        "2026-12-01 09:00", "2026-12-01 10:00")
    add(root, "Thad", "THF/SSACT", "subactor call",
        "2026-12-01 10:00", "2026-12-01 11:00", status="billed")
    add(root, "Thad", "OTHER", "travel",
        "2026-12-02 09:00", "2026-12-02 09:30", status="ate")
    add(root, "Noah", "THF", "noah work",
        "2026-12-03 09:00", "2026-12-03 10:00")
    return root
