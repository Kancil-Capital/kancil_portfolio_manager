"""
routers/overview.py: the admin's fund overview (issue #10), against local Supabase.
public.authz_list_groups itself is tested in supabase/tests/04_list_groups.sql.

seed.sql's teams: Alpha (pm@, analyst@) lists NVDA and ASML; Beta (analyst2@)
lists NVDA and AAPL. Each test dates those rows itself; restore_tickers puts
them back afterwards. Prices come from yfinance (external), so it's replaced.
"""

from datetime import datetime, timedelta, timezone

import pytest

import db.supabase as db
from routers import groups, overview
from tests.helpers import ALPHA_ID, BETA_ID, SEEDED_IDS, auth_header, client_for, token_for

NOW = datetime.now(timezone.utc)


def _ago(days: float) -> str:
    return (NOW - timedelta(days=days)).isoformat()


def _date(group: str, ticker: str, days_ago: float) -> None:
    db.get_client().table("group_tickers").update({"added_at": _ago(days_ago)}) \
        .eq("group_id", group).eq("ticker", ticker).execute()


@pytest.fixture(autouse=True)
def lists(restore_tickers):
    _date(ALPHA_ID, "NVDA", 30)
    _date(ALPHA_ID, "ASML", 2)
    _date(BETA_ID, "NVDA", 1)
    _date(BETA_ID, "AAPL", 10)


@pytest.fixture
def prices(monkeypatch) -> list[str]:
    import pandas as pd

    import services.market_service as market_service
    calls: list[str] = []

    def price_df(ticker, period="5d"):
        calls.append(ticker)
        return pd.DataFrame({"close": [100.0, 101.0]})

    groups.clear_snapshot_cache()   # the overview reuses the group dashboard's snapshots
    monkeypatch.setattr(market_service, "get_raw_price_df", price_df)
    monkeypatch.setattr(market_service, "get_upcoming_earnings", lambda tickers, days_ahead=90: [])
    yield calls
    groups.clear_snapshot_cache()


def _get(name: str):
    return client_for(overview.router).get("/api/overview", headers=auth_header(token_for(name)))


@pytest.mark.parametrize("name, code", [
    ("admin", 200), ("pm", 403), ("analyst", 403), ("viewer", 403),
])
def test_only_dashboard_firm_opens_the_overview(prices, name, code):
    r = _get(name)
    assert r.status_code == code
    if code == 403:
        assert r.json() == {"detail": "Missing permission: dashboard.firm"}
        assert prices == []


def test_dashboard_firm_alone_is_not_enough(prices, monkeypatch):
    # RLS only returns every team's list to groups.read_all, so without it the
    # overview would show every team empty; it refuses instead
    principal = {**db.get_principal(SEEDED_IDS["admin"]),
                 "permissions": ["research.read", "dashboard.firm"]}
    monkeypatch.setattr(db, "get_principal", lambda _uid: principal)
    r = _get("admin")
    assert r.status_code == 403
    assert r.json() == {"detail": "Missing permission: groups.read_all"}


def test_tickers_of_a_team_missing_from_the_roster_are_left_out(prices, monkeypatch):
    # A team created between the roster read and the list read: Beta is unknown
    alpha_only = [g for g in db.list_groups() if g["slug"] == "alpha"]
    monkeypatch.setattr(db, "list_groups", lambda: alpha_only)
    body = _get("admin").json()
    assert [t["slug"] for t in body["teams"]] == ["alpha"]
    assert [(t["ticker"], t["teams"]) for t in body["tickers"]] == [
        ("ASML", ["alpha"]), ("NVDA", ["alpha"])]
    assert sorted(prices) == ["ASML", "NVDA"]       # no snapshot for Beta's AAPL


def test_without_a_token_is_401():
    assert client_for(overview.router).get("/api/overview").status_code == 401


def test_team_progress(prices):
    teams = {t["slug"]: t for t in _get("admin").json()["teams"]}
    assert {"alpha", "beta"} <= teams.keys()
    alpha = teams["alpha"]
    assert sorted((m["email"], m["role"]) for m in alpha["members"]) == [
        ("analyst@kancil.test", "analyst"), ("pm@kancil.test", "pm")]
    assert (alpha["tracked"], alpha["added_this_week"]) == (2, 1)
    assert alpha["last_activity"][:16] == _ago(2)[:16]
    assert (teams["beta"]["tracked"], teams["beta"]["added_this_week"]) == (2, 1)


def test_a_team_with_an_empty_list(prices):
    db.get_client().table("group_tickers").delete().eq("group_id", BETA_ID).execute()
    beta = {t["slug"]: t for t in _get("admin").json()["teams"]}["beta"]
    assert (beta["tracked"], beta["added_this_week"], beta["last_activity"]) == (0, 0, None)
    assert [m["email"] for m in beta["members"]] == ["analyst2@kancil.test"]


def test_tickers_across_teams_most_shared_first(prices):
    tickers = _get("admin").json()["tickers"]
    assert [(t["ticker"], t["teams"]) for t in tickers] == [
        ("NVDA", ["alpha", "beta"]), ("AAPL", ["beta"]), ("ASML", ["alpha"])]
    assert tickers[0]["name"] == "NVIDIA Corporation"
    assert tickers[0]["snapshot"]["price"] == 101.0


def test_one_price_lookup_per_ticker_however_many_teams(prices):
    _get("admin")
    assert sorted(prices) == ["AAPL", "ASML", "NVDA"]


def test_group_lists_are_read_as_the_caller(prices, monkeypatch):
    tokens = []
    real = db.list_all_group_tickers

    def spy(token):
        tokens.append(token)
        return real(token)

    monkeypatch.setattr(db, "list_all_group_tickers", spy)
    assert _get("admin").status_code == 200
    assert tokens == [token_for("admin")]
