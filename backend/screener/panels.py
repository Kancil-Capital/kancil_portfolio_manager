"""
screener/panels.py
Inspector text and slider ranges per metric, from backend/config/metric_panels.yaml.
Re-read when the file changes; an invalid edit keeps the last good version.
"""

import logging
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


_loaded: dict[Path, tuple[int, dict[str, Panel]]] = {}


def load_panels(path: Path = PANELS_PATH) -> dict[str, Panel]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {key: Panel.model_validate(value) for key, value in raw.items()}


def get_panels(path: Path = PANELS_PATH) -> dict[str, Panel]:
    mtime = path.stat().st_mtime_ns
    cached = _loaded.get(path)
    if cached and cached[0] == mtime:
        return cached[1]
    try:
        panels = load_panels(path)
    except (yaml.YAMLError, ValueError) as e:
        if not cached:
            raise
        log.error(f"Invalid metric_panels.yaml edit, keeping last good version: {e}")
        panels = cached[1]
    _loaded[path] = (mtime, panels)
    return panels
