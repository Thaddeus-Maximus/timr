"""Web-UI writes for timr.yaml: round-trip YAML so comments survive."""
from __future__ import annotations

import io
import re
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap

from . import config as config_mod
from .paths import atomic_write
from .writes import WriteError

_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def save(root: Path, fields: dict, colors: list[tuple[str, str]]) -> None:
    path = root / config_mod.CONFIG_NAME
    y = YAML()
    y.preserve_quotes = True
    y.width = 4096
    y.indent(mapping=2, sequence=4, offset=2)
    text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    data = y.load(text) if text.strip() else None
    if data is None:
        data = CommentedMap()
    if not isinstance(data, dict):
        raise WriteError("timr.yaml is not a mapping")

    for key in ("timezone", "user", "default_terms", "invoice_format"):
        data[key] = str(fields.get(key, "") or "")
    for key in ("round",):
        data[key] = str(fields.get(key, "none") or "none")
    for key, cast in (("default_markup", float), ("invoice_start", int)):
        try:
            data[key] = cast(fields.get(key) or (0 if key == "default_markup" else 1))
        except (TypeError, ValueError):
            raise WriteError(f"{key} must be a number") from None

    business = dict(config_mod.DEFAULTS["business"])
    for k in business:
        business[k] = str(fields.get("business_" + k, "") or "")
    data["business"] = business

    rules = []
    for pattern, color in colors:
        pattern, color = str(pattern or "").strip(), str(color or "").strip()
        if not pattern:
            continue
        try:
            re.compile(pattern)
        except re.error as e:
            raise WriteError(f"bad color regex {pattern!r}: {e}") from None
        if not (_HEX.match(color) or color.lower() in config_mod.COLOR_NAMES):
            raise WriteError(f"unknown color {color!r}; use a name or #rrggbb")
        rules.append({"match": pattern, "color": color})
    data["colors"] = rules

    buf = io.StringIO()
    y.dump(data, buf)
    atomic_write(path, buf.getvalue())
