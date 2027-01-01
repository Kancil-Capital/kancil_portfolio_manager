"""
screener/panels.py
Inspector text and slider ranges per metric, from backend/config/metric_panels.yaml.
Re-read when the file changes; an invalid or missing file keeps the last good version.
"""

import logging
import threading
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, field_validator

log = logging.getLogger(__name__)

PANELS_PATH = Path(__file__).resolve().parent.parent / "config" / "metric_panels.yaml"


class Default(BaseModel):
    op: Literal[">=", "<="]
    threshold: float


class Panel(BaseModel):
    interpretation: str = ""
    false_exclusions: str = ""
    slider: tuple[float, float, float]  # min, max, step
    default: Default

    @field_validator("slider")
    @classmethod
    def _range(cls, s: tuple[float, float, float]) -> tuple[float, float, float]:
        if s[0] >= s[1] or s[2] <= 0:
            raise ValueError("slider needs min < max and a positive step")
        return s


# For a metric added without a panel yet: no text and a plain 0-1 slider, not a 500
EMPTY_PANEL = Panel(slider=(0, 1, 0.01), default=Default(op=">=", threshold=0))

_lock = threading.Lock()
_loaded: dict[Path, tuple[int, dict[str, Panel]]] = {}


def load_panels(path: Path = PANELS_PATH) -> dict[str, Panel]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {key: Panel.model_validate(value) for key, value in raw.items()}


def get_panels(path: Path = PANELS_PATH) -> dict[str, Panel]:
    with _lock:
        cached = _loaded.get(path)
        mtime = cached[0] if cached else 0
        try:
            mtime = path.stat().st_mtime_ns
            if cached and cached[0] == mtime:
                return cached[1]
            panels = load_panels(path)
        except (OSError, yaml.YAMLError, ValueError) as e:
            if not cached:
                raise
            log.error(f"metric_panels.yaml is missing or invalid, keeping last good version: {e}")
            panels = cached[1]
        _loaded[path] = (mtime, panels)
        return panels
