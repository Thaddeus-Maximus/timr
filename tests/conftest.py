from pathlib import Path

import pytest


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "timr.yaml").write_text(
        "timezone: America/Chicago\nround: none\nuser: Thad\n", encoding="utf-8")
    (tmp_path / "Thad.md").write_text("", encoding="utf-8")
    (tmp_path / "Noah.md").write_text("", encoding="utf-8")
    return tmp_path


@pytest.fixture
def seeded(root: Path) -> Path:
    (root / "Thad.md").write_text(
        "@2026-12-01 09:00-10:00 THF - reviewed the lease\n"
        "@2026-12-01 10:00-11:00 THF/SSACT - subactor call #billed\n"
        "@2026-12-02 09:00-09:30 OTHER - travel #ate\n", encoding="utf-8")
    (root / "Noah.md").write_text(
        "@2026-12-03 09:00-10:00 THF - noah work\n", encoding="utf-8")
    return root
