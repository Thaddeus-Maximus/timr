"""Zip export/import of the data root.

The Markdown files, config and receipts are the truth; the SQLite index in
``.timr/`` is derived and deliberately left out of backups.
"""
from __future__ import annotations

import io
import json
import os
import stat
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

MANIFEST = "timr-backup.json"
FORMAT = 1
MAX_FILE = 32 * 1024 * 1024
MAX_TOTAL = 256 * 1024 * 1024
SKIP_DIRS = {".timr", "__pycache__", ".git", ".pytest_cache", "node_modules"}
ALLOWED = {".md", ".markdown", ".txt", ".yaml", ".yml", ".json", ".csv",
           ".xlsx", ".xls", ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".heic",
           ".sqlite"}


class BackupError(ValueError):
    """An archive can't be read or contains an unsafe entry."""


def _write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".timr-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def source_files(root: Path, dest: Path | None = None) -> list[Path]:
    """Every file worth backing up, in a stable order. Hidden/derived files are out."""
    root = root.resolve()
    skip = {dest.resolve()} if dest is not None else set()
    out = []
    for p in root.rglob("*"):
        rel = p.relative_to(root)
        if not p.is_file() or p.is_symlink() or p in skip:
            continue
        if p.name.startswith(".") or any(part.startswith(".") or part in SKIP_DIRS
                                         for part in rel.parts[:-1]):
            continue
        out.append(p)
    return sorted(out, key=lambda p: p.relative_to(root).as_posix())


def export_zip(root: Path, dest: Path | None = None) -> dict:
    """Write a backup archive to *dest* (default: a timestamped file in the cwd)."""
    root = root.resolve()
    if dest is None:
        dest = Path.cwd() / f"timr-backup-{datetime.now():%Y%m%d-%H%M%S}.zip"
    dest = Path(dest).resolve()
    files = source_files(root, dest)
    manifest = {"app": "timr", "format": FORMAT, "created": datetime.now().isoformat(timespec="seconds"),
                "root": root.name, "files": len(files)}
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(MANIFEST, json.dumps(manifest, indent=2))
            for p in files:
                z.write(p, p.relative_to(root).as_posix())
        os.replace(tmp, dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return {"path": dest, "files": len(files), "bytes": dest.stat().st_size, "manifest": manifest}


def _safe_rel(name: str) -> Path | None:
    """Turn a zip entry name into a safe relative path, or None if it isn't one."""
    raw = str(name or "").replace("\\", "/").strip()
    if not raw or raw.startswith("/") or raw.endswith("/"):
        return None
    parts = PurePosixPath(raw).parts
    if not parts or any(part in ("", ".", "..") or part.startswith(".")
                        or ":" in part for part in parts):
        return None
    if any(part in SKIP_DIRS for part in parts):
        return None
    if PurePosixPath(parts[-1]).suffix.lower() not in ALLOWED:
        return None
    return Path(*parts)


def import_zip(root: Path, src, overwrite: bool = True) -> dict:
    """Merge a backup into *root*. *src* is a path, bytes or a binary file object.

    Unsafe entries (path traversal, links, executables, oversized files) are
    refused one by one and reported in ``rejected``; valid files still import.
    """
    root = root.resolve()
    source = io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else src
    stats = {"added": 0, "updated": 0, "skipped": 0, "rejected": [], "manifest": None}
    total = 0
    try:
        with zipfile.ZipFile(source) as z:
            bad = z.testzip()
            if bad:
                raise BackupError(f"corrupt entry in archive: {bad}")
            for info in z.infolist():
                if info.is_dir():
                    continue
                name = info.filename
                if name == MANIFEST:
                    try:
                        stats["manifest"] = json.loads(z.read(info))
                    except (ValueError, UnicodeDecodeError, KeyError):
                        pass
                    continue
                rel = _safe_rel(name)
                if rel is None:
                    stats["rejected"].append((name, "unsafe or unsupported path"))
                    continue
                if stat.S_ISLNK(info.external_attr >> 16):
                    stats["rejected"].append((name, "symlink"))
                    continue
                if info.file_size > MAX_FILE:
                    stats["rejected"].append((name, "file too large"))
                    continue
                total += info.file_size
                if total > MAX_TOTAL:
                    raise BackupError("archive exceeds the 256 MB limit")
                dest = (root / rel).resolve()
                if root not in dest.parents:
                    stats["rejected"].append((name, "outside the data root"))
                    continue
                existed = dest.exists()
                if existed and not overwrite:
                    stats["skipped"] += 1
                    continue
                try:
                    data = z.read(info)
                    _write_bytes(dest, data)
                except (OSError, zipfile.BadZipFile) as e:
                    stats["rejected"].append((name, f"couldn't write: {e}"))
                    continue
                stats["updated" if existed else "added"] += 1
    except (zipfile.BadZipFile, OSError, EOFError, RuntimeError) as e:
        raise BackupError(f"can't read archive: {e}") from None
    return stats


def summary(stats: dict) -> str:
    parts = [f"{stats['added']} added", f"{stats['updated']} updated",
             f"{stats['skipped']} skipped"]
    if stats["rejected"]:
        parts.append(f"{len(stats['rejected'])} refused")
    return ", ".join(parts)
