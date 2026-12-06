"""
Screener API: definitions and results for any signed-in user, cycle rebuild for
admins only, and one rebuild at a time. The pipeline and auth are faked.
"""

import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import routers.screener as screener
from core.auth import get_current_user
from screener.config_loader import load_config

ANALYST = {"email": "analyst@kancil.test"}
ADMIN = {"email": "admin@kancil.test", "app_metadata": {"role": "admin"}}
SELF_PROMOTED = {"email": "x@kancil.test", "user_metadata": {"role": "admin"}}


def client_as(user):
    app = FastAPI()
    app.include_router(screener.router)
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


@pytest.fixture
def builds(monkeypatch):
    calls = []
    done = threading.Event()
    monkeypatch.setattr(screener, "build_cycle", lambda cfg: (calls.append(cfg.cycle), done.set()))
    return calls, done


def test_definitions_include_filters_pathways_and_panel_text():
    body = client_as(ANALYST).get("/api/screener/definitions").json()
    config = body["config"]
    assert config["theme"]["name"] == "Energy" and config["universe"]["regions"] == ["us", "gb"]
    assert {p["id"] for p in config["pathways"]} == {"quality", "value", "growth", "turnaround"}
    roic = next(m for m in body["metrics"] if m["key"] == "roic")
    assert roic["unit"] == "pct" and roic["definition"] and roic["false_exclusions"]
    assert roic["slider"] == [0, 0.3, 0.01] and roic["default_op"] == ">="


def test_results_run_the_pipeline_for_the_current_config(monkeypatch):
    run = screener.pipeline.run_screen(load_config(), [])
    monkeypatch.setattr(screener.pipeline, "get_results", lambda cfg: run)
    body = client_as(ANALYST).get("/api/screener/results").json()
    assert body["cycle"] == "2026-C1" and body["funnel"][0]["count"] == 0


def test_run_screens_an_edited_config(monkeypatch):
    seen = []
    monkeypatch.setattr(screener.pipeline, "get_results",
                        lambda cfg: seen.append(cfg) or screener.pipeline.run_screen(cfg, []))
    raw = load_config().model_dump(mode="json")
    raw["eligibility"][0]["threshold"] = 2e9
    assert client_as(ANALYST).post("/api/screener/run", json=raw).status_code == 200
    assert seen[0].eligibility[0].threshold == 2e9


@pytest.mark.parametrize("edit", [
    lambda raw: raw["eligibility"][0].update(metric="nope"),     # unknown metric
    lambda raw: raw["eligibility"][0].update(threshold=[2, 1]),  # invalid threshold
])
def test_run_rejects_invalid_config(edit):
    raw = load_config().model_dump(mode="json")
    edit(raw)
    assert client_as(ANALYST).post("/api/screener/run", json=raw).status_code == 422


@pytest.mark.parametrize("user, expected", [(ADMIN, 202), (ANALYST, 403), (SELF_PROMOTED, 403)])
def test_cycle_build_is_admin_only(builds, user, expected):
    r = client_as(user).post("/api/screener/cycle")
    assert r.status_code == expected
    calls, done = builds
    if expected == 202:
        assert done.wait(2) and calls == ["2026-C1"]
    else:
        assert calls == []


def test_cycle_build_rejects_a_second_build_while_running(builds):
    with screener._build_lock:
        assert client_as(ADMIN).post("/api/screener/cycle").status_code == 409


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


def test_is_admin_ignores_user_metadata():
    assert screener._is_admin(ADMIN) and not screener._is_admin(SELF_PROMOTED)
