"""
screener/config_loader.py
Loads backend/config/screener_config.yaml and reloads it when the file changes.

get_config() checks the file's mtime on every call (a stat, no watcher thread).
An invalid edit is logged and the last good config stays in use; only a bad file
at first load raises, because there is nothing to fall back to.
"""

import logging
import threading
from pathlib import Path

import yaml

from screener.config import ScreenerConfig

log = logging.getLogger(__name__)

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "screener_config.yaml"

_lock = threading.Lock()
_loaded: dict[Path, tuple[int, ScreenerConfig]] = {}  # path -> (mtime_ns seen, last good)


def check_metrics(config: ScreenerConfig) -> ScreenerConfig:
    """Raise ValueError if a filter names a metric the registry doesn't have."""
    from screener.metrics import REGISTRY  # late import: metrics pulls in the DB client

    unknown = config.metric_keys() - REGISTRY.keys()
    if unknown:
        raise ValueError(f"unknown metrics in screener config: {', '.join(sorted(unknown))}")
    return config


def load_config(path: Path = CONFIG_PATH) -> ScreenerConfig:
    """Parse and validate the file. Raises on a missing, malformed or invalid file."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return check_metrics(ScreenerConfig.model_validate(raw or {}))


def get_config(path: Path = CONFIG_PATH) -> ScreenerConfig:
    """The current config, reloaded if the file changed since the last call."""
    with _lock:
        cached = _loaded.get(path)
        try:
            mtime = path.stat().st_mtime_ns
        except OSError as e:
            if cached:
                log.error(f"Screener config unreadable, keeping last good version: {e}")
                return cached[1]
            raise

        if cached and cached[0] == mtime:
            return cached[1]

        try:
            config = load_config(path)
        except (OSError, yaml.YAMLError, ValueError) as e:  # ValidationError is a ValueError
            if not cached:
                raise
            log.error(f"Invalid screener config edit, keeping last good version: {e}")
            _loaded[path] = (mtime, cached[1])  # don't re-parse until it changes again
            return cached[1]

        log.info(f"Screener config loaded (cycle {config.cycle}, theme {config.theme.name})")
        _loaded[path] = (mtime, config)
        return config
