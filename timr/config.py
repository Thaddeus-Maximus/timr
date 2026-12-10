"""Settings from ``timr.yaml`` in the data root."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ruamel.yaml import YAML

CONFIG_NAME = "timr.yaml"

# Named colours for job chips. Anything else must be a #rrggbb value.
COLOR_NAMES = {
    "blue": "#1f64c8", "red": "#d32f2f", "green": "#2e9d47",
    "orange": "#d97706", "purple": "#7b4fb8", "yellow": "#9a7d00",
    "gray": "#6b7280", "grey": "#6b7280", "brown": "#3d2e17",
}
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


@dataclass
class ColorRule:
    pattern: re.Pattern
    color: str          # #rrggbb

    def matches(self, job: str) -> bool:
        return bool(self.pattern.search(job))


DEFAULTS = {
    "timezone": "America/Chicago",
    "round": "none",   # none | 6m | 15m | 30m (or a number of minutes)
    "user": "",        # default person for CLI commands
    "default_terms": "net30",
    "default_markup": 0,
    "invoice_format": "INV-{seq:04d}",
    "invoice_start": 1,
    "business": {"name": "", "address": "", "email": "", "phone": "", "tax_id": ""},
}


@dataclass
class Config:
    raw: dict
    colors: list[ColorRule] = None

    def __post_init__(self):
        if self.colors is None:
            self.colors = []

    @property
    def invoice_format(self) -> str:
        fmt = str(self.raw.get("invoice_format") or "")
        return fmt if "{seq" in fmt else "INV-{seq:04d}"

    def invoice_start(self) -> int:
        try:
            return max(1, int(self.raw.get("invoice_start") or 1))
        except (TypeError, ValueError):
            return 1

    def business(self) -> dict:
        base = dict(DEFAULTS["business"])
        given = self.raw.get("business") or {}
        if isinstance(given, dict):
            base.update(given)
        return base

    def job_color(self, job: str) -> str:
        """First matching rule's colour, or '' if none / invalid."""
        for rule in self.colors:
            if rule.matches(job):
                return rule.color
        return ""

    def __getitem__(self, key):
        return self.raw[key]

    def get(self, key, default=None):
        return self.raw.get(key, default)

    @property
    def rounding(self) -> int:
        """Minutes to round durations to for display; 0 means exact."""
        v = self.raw.get("round", "none")
        if v is None:
            return 0
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return max(0, int(v))
        s = str(v).strip().lower().replace(" ", "")
        if s in ("none", "exact", "off", "false", "0", "0m"):
            return 0
        if s in ("tenth", "0.1h", "6m"):
            return 6
        if s in ("quarter", "15m"):
            return 15
        if s in ("half", "30m"):
            return 30
        m = re.fullmatch(r"(\d+)m?", s)
        if m:
            return int(m.group(1))
        return 0


def load(root: Path) -> Config:
    path = root / CONFIG_NAME
    data: dict = {}
    if path.exists():
        try:
            loaded = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
        except Exception:
            loaded = None
        if isinstance(loaded, dict):
            data = loaded
    return from_dict(data)


def from_dict(data: dict) -> Config:
    raw = {**DEFAULTS, **(data or {})}
    colors: list[ColorRule] = []
    for item in raw.get("colors") or []:
        if not isinstance(item, dict):
            continue
        match, color = item.get("match"), item.get("color")
        if not match or not color:
            continue
        try:
            pattern = re.compile(str(match))
        except re.error:
            continue
        css = str(color).strip()
        css = css if _HEX.match(css) else COLOR_NAMES.get(css.lower(), "")
        if css:
            colors.append(ColorRule(pattern, css))
    return Config(raw=raw, colors=colors)
