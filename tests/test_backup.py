import stat
import zipfile
from pathlib import Path

import pytest

from timr import backup
from timr.api import Timer


def _make_zip(dest: Path, files: dict[str, str], manifest: bool = True) -> Path:
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        if manifest:
            z.writestr(backup.MANIFEST, '{"app": "timr", "format": 1}')
        for name, text in files.items():
            z.writestr(name, text)
    return dest


def test_export_includes_database_and_config(seeded):
    (seeded / "items").mkdir(exist_ok=True)
    (seeded / "items" / "receipt.pdf").write_bytes(b"%PDF-1.4 fake")
    (seeded / ".hidden.txt").write_text("secret", encoding="utf-8")
    state = seeded / ".timr"
    state.mkdir(exist_ok=True)
    (state / "index.sqlite").write_bytes(b"derived")

    dest = seeded / "my-backup.zip"
    info = backup.export_zip(seeded, dest)
    with zipfile.ZipFile(dest) as z:
        names = set(z.namelist())
    assert backup.MANIFEST in names
    assert {"timr.yaml", "timr.sqlite", "items/receipt.pdf"} <= names
    assert not any(n.startswith((".timr/", ".hidden")) or n == "my-backup.zip" for n in names)
    assert info["files"] == 3


def test_import_round_trip(seeded, tmp_path):
    archive = tmp_path / "backup.zip"
    info = backup.export_zip(seeded, archive)
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    (fresh / "timr.yaml").write_text("user: Thad\n", encoding="utf-8")
    stats = backup.import_zip(fresh, archive)
    assert stats["added"] + stats["updated"] == info["files"]
    assert Timer(fresh, "Thad").summary()["entries"] == 3


def test_import_refuses_unsafe_entries_one_by_one(seeded, tmp_path):
    with zipfile.ZipFile(tmp_path / "evil.zip", "w") as z:
        z.writestr(backup.MANIFEST, "{}")
        z.writestr("good.md", "ok")
        z.writestr("../escape.md", "bad")
        z.writestr("/absolute.md", "bad")
        z.writestr("C:/drive.md", "bad")
        z.writestr(".timr/index.sqlite", "bad")
        z.writestr("run.exe", "bad")
        link = zipfile.ZipInfo("link.md")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(link, "Thad.md")
    stats = backup.import_zip(seeded, tmp_path / "evil.zip")
    assert stats["added"] == 1 and len(stats["rejected"]) == 6


def test_import_overwrite_and_skip(seeded, tmp_path):
    archive = _make_zip(tmp_path / "b.zip", {"note.md": "new"})
    assert backup.import_zip(seeded, archive)["added"] == 1
    archive = _make_zip(tmp_path / "b.zip", {"note.md": "ignored"})
    stats = backup.import_zip(seeded, archive, overwrite=False)
    assert stats["skipped"] == 1 and stats["updated"] == 0
    assert (seeded / "note.md").read_text(encoding="utf-8") == "new"


def test_import_bad_archive_and_total_limit(seeded, tmp_path, monkeypatch):
    with pytest.raises(backup.BackupError):
        backup.import_zip(seeded, b"not a zip")
    archive = _make_zip(tmp_path / "small.zip", {"note.md": "a fair amount of text"})
    monkeypatch.setattr(backup, "MAX_TOTAL", 3)
    with pytest.raises(backup.BackupError, match="256 MB"):
        backup.import_zip(seeded, archive)
