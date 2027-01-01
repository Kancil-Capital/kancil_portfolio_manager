"""
Screener engine: PASS/FAIL/UNKNOWN per filter, the mode decides the effect of a
FAIL, the missing-data rule decides the effect of an UNKNOWN, and every result
carries a readable reason.
"""

import pytest

from screener import engine
from screener.config import Filter


def f(**kw) -> Filter:
    return Filter(**({"id": "roe", "metric": "roe", "threshold": 0.15} | kw))


def run(filt, value, region="us", unit="pct", **kw):
    return engine.evaluate(filt, value, region, label="ROE", unit=unit, **kw)


@pytest.mark.parametrize("value, unit, text", [
    (2.1e11, "usd", "$210.0bn"), (5.2e6, "usd", "$5.2m"), (1.5e12, "usd", "$1.5tn"),
    (950.0, "usd", "$950"), (0.162, "pct", "16.2%"), (0.031, "pp", "+3.1pp"),
    (-0.02, "pp", "-2.0pp"), (4.25, "x", "4.2x"), (1.5, "years", "1.5 yrs"),
    (1.0, "flag", "yes"), (0.0, "flag", "no"), (3.0, "count", "3"),
])
def test_format_value(value, unit, text):
    assert engine.format_value(value, unit) == text


@pytest.mark.parametrize("op, value, threshold, ok", [
    (">=", 0.15, 0.15, True), (">=", 0.14, 0.15, False),
    ("<=", 1.0, 1.0, True), ("<=", 1.1, 1.0, False),
    ("between", 0.0, (0, 5), True), ("between", 5.0, (0, 5), True),
    ("between", -1.0, (0, 5), False), ("between", 5.1, (0, 5), False),
])
def test_passes(op, value, threshold, ok):
    assert engine.passes(op, value, threshold) is ok


@pytest.mark.parametrize("mode, value, outcome, effect", [
    ("hard", 0.20, "PASS", "none"), ("hard", 0.10, "FAIL", "exclude"),
    ("soft", 0.20, "PASS", "none"), ("soft", 0.10, "FAIL", "flag"),
    ("desc", 0.10, "FAIL", "none"),  # a desc filter with a threshold never acts
])
def test_mode_decides_effect_of_a_fail(mode, value, outcome, effect):
    r = run(f(mode=mode), value)
    assert (r.outcome, r.effect) == (outcome, effect)


@pytest.mark.parametrize("mode, missing, effect", [
    ("hard", "exclude", "exclude"), ("hard", "flag", "flag"), ("hard", "ignore", "none"),
    ("soft", "flag", "flag"), ("desc", "exclude", "none"),
])
def test_missing_rule_decides_effect_of_unknown(mode, missing, effect):
    r = run(f(mode=mode, missing=missing), None, missing_reason="not scraped yet")
    assert (r.outcome, r.effect) == ("UNKNOWN", effect)
    assert r.reason == "ROE unknown: not scraped yet"


def test_reasons_are_readable():
    assert run(f(), 0.162).reason == "ROE 16.2% ≥ 15.0%"
    assert run(f(), 0.12).reason == "ROE 12.0% < 15.0%"
    assert run(f(op="<=", threshold=1.0), 1.4, unit="x").reason == "ROE 1.4x > 1.0x"
    assert run(f(op="between", threshold=(0, 5)), 6.0, unit="x").reason == \
        "ROE 6.0x outside 0.0x–5.0x"
    assert run(f(threshold=1), 0.0, unit="flag").reason == "ROE no"


def test_descriptive_without_threshold_is_info():
    r = run(f(mode="desc", threshold=None), 11.3, unit="x")
    assert (r.outcome, r.effect, r.reason) == ("INFO", "none", "ROE 11.3x")


def test_region_threshold_and_ids():
    filt = f(threshold=0.15, by_region={"gb": 0.10})
    assert run(filt, 0.12, region="gb").outcome == "PASS"
    r = run(filt, 0.12, region="us", filter_id="quality.roe")
    assert (r.outcome, r.threshold, r.filter_id, r.metric) == ("FAIL", 0.15, "quality.roe", "roe")
