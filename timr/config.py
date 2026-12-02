"""Settings from ``timr.yaml`` in the data root."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ruamel.yaml import YAML

CONFIG_NAME = "timr.yaml"

DEFAULTS = {
    "timezone": "America/Chicago",
    "round": "none",   # none | 6m | 15m | 30m (or a number of minutes)
    "user": "",        # default person for CLI commands
}


@dataclass
class Config:
    raw: dict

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
    return Config(raw={**DEFAULTS, **(data or {})})
