"""
Screener API: every route needs research.read, building a cycle needs
screener.manage (admins), and one build runs at a time. Requests log in as
seed.sql users against local Supabase; the pipeline, which calls Yahoo, is faked.
"""

import threading

import pytest

import routers.screener as screener
from screener.config_loader import load_config
from tests.helpers import auth_header, client_for, token_for


def call(method: str, path: str, user: str, json=None):
    return client_for(screener.router).request(method, path, json=json,
                                               headers=auth_header(token_for(user)))


@pytest.fixture
def builds(monkeypatch):
    calls = []
    done = threading.Event()
    monkeypatch.setattr(screener, "build_cycle", lambda cfg: (calls.append(cfg.cycle), done.set()))
    return calls, done


def test_definitions_include_filters_pathways_and_panel_text():
    body = call("GET", "/api/screener/definitions", "viewer").json()
    config = body["config"]
    assert config["theme"]["name"] == load_config().theme.name
    assert config["universe"]["regions"] == ["us", "gb"]
    assert {p["id"] for p in config["pathways"]} == {"quality", "value", "growth", "turnaround"}
    roic = next(m for m in body["metrics"] if m["key"] == "roic")
    assert roic["unit"] == "pct" and roic["definition"] and roic["false_exclusions"]
    assert roic["slider"] == [0, 0.3, 0.01] and roic["default_op"] == ">="


def test_a_metric_without_a_panel_still_gets_a_definition(monkeypatch):
    monkeypatch.setattr(screener, "get_panels", lambda: {})
    r = call("GET", "/api/screener/definitions", "viewer")
    assert r.status_code == 200 and r.json()["metrics"][0]["interpretation"] == ""


def test_results_run_the_pipeline_for_the_current_config(monkeypatch):
    run = screener.pipeline.run_screen(load_config(), [])
    monkeypatch.setattr(screener.pipeline, "get_results", lambda cfg: run)
    body = call("GET", "/api/screener/results", "analyst").json()
    assert body["cycle"] == load_config().cycle and body["funnel"][0]["count"] == 0


def test_run_screens_an_edited_config(monkeypatch):
    seen = []
    monkeypatch.setattr(screener.pipeline, "get_results",
                        lambda cfg: seen.append(cfg) or screener.pipeline.run_screen(cfg, []))
    raw = load_config().model_dump(mode="json")
    raw["eligibility"][0]["threshold"] = 2e9
    assert call("POST", "/api/screener/run", "viewer", json=raw).status_code == 200
    assert seen[0].eligibility[0].threshold == 2e9


@pytest.mark.parametrize("edit", [
    lambda raw: raw["eligibility"][0].update(metric="nope"),     # unknown metric
    lambda raw: raw["eligibility"][0].update(threshold=[2, 1]),  # invalid threshold
    lambda raw: raw.update(cycle="2019-C1"),                     # not this cycle
])
def test_run_rejects_invalid_config(edit):
    raw = load_config().model_dump(mode="json")
    edit(raw)
    assert call("POST", "/api/screener/run", "analyst", json=raw).status_code == 422


@pytest.mark.parametrize("user, expected", [
    ("admin", 202), ("pm", 403), ("analyst", 403), ("viewer", 403),
])
def test_only_screener_managers_can_build_a_cycle(builds, user, expected):
    r = call("POST", "/api/screener/cycle", user)
    assert r.status_code == expected
    calls, done = builds
    if expected == 202:
        assert done.wait(2) and calls == [load_config().cycle]
    else:
        assert calls == []


def test_cycle_build_rejects_a_second_build_while_running(builds):
    with screener._build_lock:
        assert call("POST", "/api/screener/cycle", "admin").status_code == 409


def test_build_cycle_runs_universe_then_scrape_and_clears_cache(monkeypatch):
    steps = []
    monkeypatch.setattr(screener.universe, "run_universe_build", lambda c: steps.append("u"))
    monkeypatch.setattr(screener.scrape, "run_cycle_scrape", lambda c: steps.append("s"))
    monkeypatch.setattr(screener.pipeline, "invalidate_cache", lambda: steps.append("c"))
    screener.build_cycle(load_config())
    assert steps == ["u", "s", "c"] and not screener._build_lock.locked()


def test_build_cycle_failure_is_logged_and_releases_lock(monkeypatch, caplog):
    def boom(c):
        raise RuntimeError("yahoo down")
    monkeypatch.setattr(screener.universe, "run_universe_build", boom)
    screener.build_cycle(load_config())
    assert "yahoo down" in caplog.text and not screener._build_lock.locked()
