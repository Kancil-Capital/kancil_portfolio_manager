"""
Screener config schema: thresholds must match their operator, pathways need a hard
condition, ids are unique and per-region thresholds name a configured region.
"""

import pytest
from pydantic import ValidationError

from screener.config import EligibilityFilter, Filter, Pathway, ScreenerConfig


def config(**overrides) -> dict:
    base = {
        "cycle": "2026-C1",
        "theme": {"name": "Energy", "sectors": ["Energy"]},
        "universe": {"regions": ["us", "gb"], "exchanges": ["LSE", "NYQ"]},
        "eligibility": [{"id": "market_cap", "stage": 1, "metric": "market_cap_usd",
                         "threshold": 1e9, "mode": "hard", "missing": "exclude"}],
        "pathways": [{"id": "quality", "label": "Quality", "conditions": [
            {"id": "roic", "metric": "roic", "threshold": 0.15, "mode": "hard"},
            {"id": "roe", "metric": "roe", "threshold": 0.15},
        ]}],
    }
    return base | overrides


def test_valid_config_parses():
    cfg = ScreenerConfig.model_validate(config())
    assert cfg.metric_keys() == {"market_cap_usd", "roic", "roe"}
    assert [f.id for f in cfg.all_filters()] == ["market_cap", "roic", "roe"]


def test_defaults_are_soft_flag_enabled():
    f = Filter(id="x", metric="roe", threshold=0.1)
    assert (f.op, f.mode, f.missing, f.enabled) == (">=", "soft", "flag", True)


@pytest.mark.parametrize("op, threshold, ok", [
    (">=", 0.1, True), ("<=", 1.0, True), ("between", (1, 2), True),
    ("between", 1.0, False), ("between", (2, 1), False), (">=", (1, 2), False),
])
def test_threshold_must_match_operator(op, threshold, ok):
    if ok:
        Filter(id="x", metric="m", op=op, threshold=threshold)
    else:
        with pytest.raises(ValidationError):
            Filter(id="x", metric="m", op=op, threshold=threshold)


def test_threshold_required_unless_descriptive():
    with pytest.raises(ValidationError):
        Filter(id="x", metric="pe", mode="soft")
    assert Filter(id="x", metric="pe", mode="desc").threshold is None


def test_threshold_for_region_falls_back_to_default():
    f = Filter(id="x", metric="m", threshold=1e9, by_region={"gb": 5e8})
    assert f.threshold_for("gb") == 5e8
    assert f.threshold_for("us") == 1e9


def test_eligibility_filter_stage_is_1_or_2():
    with pytest.raises(ValidationError):
        EligibilityFilter(id="x", metric="m", threshold=1, stage=3)


def test_pathway_without_hard_condition_is_allowed():
    # The page lets analysts build one up; the pipeline shortlists nobody through it
    p = Pathway(id="p", label="P", conditions=[{"id": "roe", "metric": "roe", "threshold": 0.1}])
    assert p.thesis == "" and p.conditions[0].mode == "soft"


def test_theme_allows_one_or_two_sectors():
    with pytest.raises(ValidationError):
        ScreenerConfig.model_validate(config(theme={"name": "x", "sectors": []}))
    with pytest.raises(ValidationError):
        ScreenerConfig.model_validate(config(theme={"name": "x", "sectors": ["a", "b", "c"]}))


def test_duplicate_ids_rejected():
    raw = config()
    raw["pathways"][0]["conditions"][1]["id"] = "roic"
    with pytest.raises(ValidationError, match="quality.roic"):
        ScreenerConfig.model_validate(raw)


def test_region_override_must_be_a_configured_region():
    raw = config()
    raw["eligibility"][0]["by_region"] = {"de": 1e9}
    with pytest.raises(ValidationError, match="unknown regions"):
        ScreenerConfig.model_validate(raw)


def test_unknown_region_in_universe_rejected():
    with pytest.raises(ValidationError):
        ScreenerConfig.model_validate(config(universe={"regions": ["fr"], "exchanges": ["X"]}))


def test_hard_pathway_condition_excludes_unknowns_unless_told_otherwise():
    p = Pathway(id="p", label="P", conditions=[
        {"id": "a", "metric": "roic", "threshold": 0.1, "mode": "hard"},
        {"id": "b", "metric": "roe", "threshold": 0.1, "mode": "hard", "missing": "flag"},
        {"id": "c", "metric": "pb", "threshold": 1.0},
    ])
    assert [c.missing for c in p.conditions] == ["exclude", "flag", "flag"]
