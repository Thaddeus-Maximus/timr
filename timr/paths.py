"""The data root is the current directory. One plain Markdown file per person."""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

STATE_DIR = ".timr"

# Files in the data root that are not a person's time log.
NON_USER_FILES = {"readme.md", "times.md"}


def data_root(path: str | Path | None = None) -> Path:
    return Path(path or os.getcwd()).resolve()


def state_dir(root: Path) -> Path:
    d = root / STATE_DIR
    d.mkdir(exist_ok=True)
    gi = d / ".gitignore"
    if not gi.exists():
        gi.write_text("*\n", encoding="utf-8")
    return d


def user_path(root: Path, user: str) -> Path:
    """A person's file at the data root. The name is validated first."""
    if not user or not re.fullmatch(r"[^\s/\\#][^/\\#]*", user) or user.startswith("."):
        raise ValueError(f"{user!r} can't be a person's name")
    p = (root / f"{user}.md").resolve()
    if p.parent != root.resolve():
        raise ValueError("person is outside the data root")
    return p


def users(root: Path) -> list[str]:
    """People are the stems of the .md files directly in the data root."""
    return sorted(p.stem for p in root.glob("*.md")
                  if not p.name.startswith(".")
                  and p.name.lower() not in NON_USER_FILES)


def rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def atomic_write(path: Path, text: str) -> None:
    """Write to a temp file in the same folder, then rename over the target."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".timr-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
