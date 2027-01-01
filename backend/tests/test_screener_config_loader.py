"""
Screener config loader: the shipped YAML is valid, edits are picked up without a
restart, and an invalid edit keeps the last good config.
"""

import os

import pytest

from screener import config_loader

GOOD = config_loader.CONFIG_PATH.read_text(encoding="utf-8")


def write(path, text, bump):
    path.write_text(text, encoding="utf-8")
    # mtime resolution can be coarse; force a visible change
    os.utime(path, ns=(bump, bump))


@pytest.fixture
def cfg_file(tmp_path):
    path = tmp_path / "screener_config.yaml"
    write(path, GOOD, 1_000_000_000)
    yield path
    config_loader._loaded.pop(path, None)


def test_shipped_config_is_valid():
    cfg = config_loader.load_config()
    assert cfg.theme.sectors == ["Energy"]
    assert cfg.universe.regions == ["us", "gb"]
    assert {p.id for p in cfg.pathways} == {"quality", "value", "growth", "turnaround"}


def test_get_config_caches_until_file_changes(cfg_file):
    first = config_loader.get_config(cfg_file)
    assert config_loader.get_config(cfg_file) is first

    write(cfg_file, GOOD.replace("cycle: 2026-C1", "cycle: 2026-C2"), 2_000_000_000)
    assert config_loader.get_config(cfg_file).cycle == "2026-C2"


@pytest.mark.parametrize("bad", [
    "cycle: [unclosed",                                      # malformed YAML
    GOOD.replace("threshold: 1.0e+9", "threshold: [1, 2]"),  # fails validation
])
def test_invalid_edit_keeps_last_good(cfg_file, bad, caplog):
    good = config_loader.get_config(cfg_file)
    write(cfg_file, bad, 2_000_000_000)
    assert config_loader.get_config(cfg_file) is good
    assert "keeping last good" in caplog.text


def test_deleted_file_keeps_last_good(cfg_file):
    good = config_loader.get_config(cfg_file)
    cfg_file.unlink()
    assert config_loader.get_config(cfg_file) is good


def test_invalid_file_at_first_load_raises(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("cycle: x", encoding="utf-8")
    with pytest.raises(Exception):
        config_loader.get_config(path)
    with pytest.raises(FileNotFoundError):
        config_loader.get_config(tmp_path / "missing.yaml")


def test_unknown_metric_key_is_rejected(tmp_path):
    path = tmp_path / "typo.yaml"
    path.write_text(GOOD.replace("metric: roic", "metric: roicc"), encoding="utf-8")
    with pytest.raises(ValueError, match="roicc"):
        config_loader.load_config(path)
