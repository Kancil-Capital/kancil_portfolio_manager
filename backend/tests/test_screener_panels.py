"""
Metric panels (inspector text, slider ranges) cover every registered metric, reject
bad slider ranges and keep the last good file on an invalid edit. Also the 12-1M
momentum metric, which is computed from cached prices.
"""

import os
from datetime import date

import pytest
from pydantic import ValidationError

from screener import panels
from screener.engine import format_value
from screener.metrics import REGISTRY, CompanyData, compute


def test_every_metric_has_a_panel_with_a_default_inside_its_slider():
    shipped = panels.load_panels()
    assert set(REGISTRY) <= set(shipped)
    for key, p in shipped.items():
        low, high, _ = p.slider
        assert low <= p.default.threshold <= high, key


@pytest.mark.parametrize("slider", [[1, 1, 0.1], [2, 1, 0.1], [0, 1, 0]])
def test_bad_slider_rejected(slider):
    with pytest.raises(ValidationError):
        panels.Panel(slider=slider, default={"op": ">=", "threshold": 0})


def test_invalid_edit_keeps_last_good(tmp_path, caplog):
    path = tmp_path / "metric_panels.yaml"
    path.write_text("roe: {slider: [0, 1, 0.1], default: {op: '>=', threshold: 0.1}}",
                    encoding="utf-8")
    good = panels.get_panels(path)
    path.write_text("roe: {slider: [1, 0, 0.1]}", encoding="utf-8")
    os.utime(path, ns=(2_000_000_000, 2_000_000_000))
    assert panels.get_panels(path) is good
    assert "keeping last good" in caplog.text
    path.unlink()  # e.g. mid-save in an editor
    assert panels.get_panels(path) is good


def prices(closes):
    return [{"close": c, "volume": 1.0} for c in closes]


def momentum(closes):
    return compute("momentum_12_1", CompanyData(row={}, snapshot=None, prices=prices(closes),
                                                rates={}, today=date(2026, 12, 6)))


def test_momentum_skips_the_latest_month_and_scales_by_volatility():
    rising = [100 * (1.001 if i % 2 else 1.003) ** i for i in range(252)]
    crash_last_month = rising[:231] + [10.0] * 21
    assert momentum(rising) > 0
    assert momentum(crash_last_month) == pytest.approx(momentum(rising[:231] + rising[231:]))
    assert momentum(rising[:150]) is None  # under ~10 months of prices


def test_num_unit_formats_two_decimals():
    assert format_value(0.8512, "num") == "0.85"
