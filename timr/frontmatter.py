"""YAML frontmatter for clients, items and bills: safe reads, round-trip writes."""
from __future__ import annotations

import io
from dataclasses import dataclass

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from .paths import atomic_write


@dataclass
class Split:
    yaml: str | None
    body: str
    body_line: int


def split(text: str) -> Split:
    lines = text.split("\n")
    if lines and lines[0].rstrip("\r") == "---":
        for i in range(1, len(lines)):
            if lines[i].rstrip("\r") in ("---", "..."):
                return Split("\n".join(lines[1:i]), "\n".join(lines[i + 1:]), i + 2)
    return Split(None, text, 1)


def load(text: str) -> tuple[dict, Split, str | None]:
    """→ (fields, split, error)."""
    sp = split(text)
    if sp.yaml is None or not sp.yaml.strip():
        return {}, sp, None
    try:
        data = YAML(typ="safe").load(sp.yaml)
    except YAMLError as e:
        return {}, sp, str(e).splitlines()[0] if str(e) else "invalid YAML"
    if data is None:
        return {}, sp, None
    if not isinstance(data, dict):
        return {}, sp, "frontmatter is not a mapping"
    return {str(k): v for k, v in data.items()}, sp, None


def _rt() -> YAML:
    y = YAML()
    y.preserve_quotes = True
    y.width = 4096
    y.indent(mapping=2, sequence=4, offset=2)
    return y


def update(path, changes: dict, remove: tuple[str, ...] = ()) -> None:
    """Rewrite only frontmatter; the body survives."""
    text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    sp = split(text)
    y = _rt()
    data = y.load(sp.yaml) if sp.yaml and sp.yaml.strip() else None
    if data is None:
        from ruamel.yaml.comments import CommentedMap
        data = CommentedMap()
    for k, v in changes.items():
        data[k] = v
    for k in remove:
        data.pop(k, None)
    buf = io.StringIO()
    if len(data):
        y.dump(data, buf)
    fm = buf.getvalue()
    body = sp.body if sp.yaml is not None else text
    out = f"---\n{fm}---\n{body}" if fm else body
    atomic_write(path, out)


def dump(fields: dict, body: str = "") -> str:
    if not fields:
        return body
    buf = io.StringIO()
    _rt().dump(fields, buf)
    return f"---\n{buf.getvalue()}---\n{body}"
