"""
routers/groups.py: group watchlists (issue #9), against local Supabase.

The database side (RLS, no direct writes) is in supabase/tests/03_group_tickers.sql.
These check the API: who may read and edit which group's list, that reads run
as the user, and that new symbols are tracked once. seed.sql's lists:
Alpha has NVDA (analyst@) and ASML (pm@); Beta has NVDA and AAPL (analyst2@).
"""

import pytest

import db.supabase as db
from routers import groups, research
from tests.helpers import ALPHA_ID, BETA_ID, SEEDED_IDS, auth_header, client_for, token_for


@pytest.fixture(autouse=True)
def _restore(restore_tickers):
    """Every test here may change the watchlists; put them back afterwards."""


@pytest.fixture
def scrapes(monkeypatch) -> list[str]:
    """Creating a ticker calls yfinance and starts a scrape: both external, so
    they're replaced. The database insert is real. Returns the scraped symbols."""
    calls: list[str] = []
    monkeypatch.setattr(research.market_service, "get_ticker_info",
                        lambda t: {"longName": f"{t} Corp"})
    monkeypatch.setattr(research, "trigger_ondemand_scrape", calls.append)
    return calls


def _call(method: str, path: str, name: str, **kw):
    headers = auth_header(token_for(name))
    return client_for(groups.router).request(method, path, headers=headers, **kw)


def _list(name: str, group: str = ALPHA_ID):
    return _call("GET", f"/api/groups/{group}/tickers", name)


def _add(name: str, ticker: str, group: str = ALPHA_ID):
    return _call("POST", f"/api/groups/{group}/tickers", name, json={"ticker": ticker})


def _remove(name: str, ticker: str, group: str = ALPHA_ID):
    return _call("DELETE", f"/api/groups/{group}/tickers/{ticker}", name)


def _on_list(group: str) -> set[str]:
    rows = db.get_client().table("group_tickers").select("ticker").eq("group_id", group).execute()
    return {r["ticker"] for r in rows.data}


# ── Who may do what ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name, read, edit", [
    ("pm", 200, True),
    ("analyst", 200, True),     # same rights as the PM (CTO, 22 Nov)
    ("cio", 200, False),        # View-as: reads every group, edits none
    ("analyst2", 403, False),   # Beta can't see Alpha
    ("admin", 403, False),
    ("viewer", 403, False),
])
def test_alpha_list_access_matrix(scrapes, name, read, edit):
    assert _list(name).status_code == read
    assert _add(name, "MU").status_code == (201 if edit else 403)
    assert _remove(name, "NVDA").status_code == (204 if edit else 403)
    assert _on_list(ALPHA_ID) == ({"ASML", "MU"} if edit else {"NVDA", "ASML"})


def test_without_a_token_is_401():
    client = client_for(groups.router)
    assert client.get(f"/api/groups/{ALPHA_ID}/tickers").status_code == 401
    r = client.post(f"/api/groups/{ALPHA_ID}/tickers", json={"ticker": "MU"})
    assert r.status_code == 401


def test_cio_reads_beta_too():
    r = _list("cio", BETA_ID)
    assert r.status_code == 200
    assert {t["ticker"] for t in r.json()} == {"NVDA", "AAPL"}


# ── Reads ──────────────────────────────────────────────────────────────────────

def test_list_returns_the_group_rows_with_shared_ticker_data():
    r = _list("analyst")
    assert r.status_code == 200
    rows = {t["ticker"]: t for t in r.json()}   # seeded together: same added_at
    assert rows.keys() == {"NVDA", "ASML"}
    nvda = rows["NVDA"]
    assert nvda["name"] == "NVIDIA Corporation" and nvda["sentiment_ready"] is True
    assert nvda["added_by"] == "analyst@kancil.test"
    assert nvda["added_by_user_id"] == SEEDED_IDS["analyst"]
    assert nvda["added_at"]


def test_reads_run_as_the_caller_so_rls_applies():
    # Straight to the database with each user's token: RLS hides Alpha from Beta
    assert {r["ticker"] for r in db.list_group_tickers(token_for("analyst"), ALPHA_ID)} == {
        "NVDA", "ASML"}
    assert db.list_group_tickers(token_for("analyst2"), ALPHA_ID) == []


def test_a_malformed_group_id_is_422():
    assert _call("GET", "/api/groups/alpha/tickers", "pm").status_code == 422


# ── Adding ─────────────────────────────────────────────────────────────────────

def test_add_a_tracked_ticker(scrapes):
    r = _add("analyst", "mu")
    assert r.status_code == 201
    assert r.json()["ticker"] == "MU"
    assert r.json()["name"] == "Micron Technology, Inc."
    assert r.json()["added_by"] == "analyst@kancil.test"
    assert r.json()["added_by_user_id"] == SEEDED_IDS["analyst"]
    assert scrapes == []                       # already tracked: no new data pull
    assert "MU" in _on_list(ALPHA_ID)
    assert "MU" not in _on_list(BETA_ID)


def test_add_a_new_symbol_tracks_it_once(scrapes):
    assert _add("pm", "AMZN").status_code == 201
    assert _add("analyst2", "AMZN", BETA_ID).status_code == 201
    assert scrapes == ["AMZN"]
    assert db.get_tracked_ticker("AMZN")["added_by"] == "pm@kancil.test"


def test_add_a_new_symbol_needs_tickers_create(scrapes, monkeypatch):
    # Every group member has tickers.create in the real matrix, so the lookup is
    # replaced to check the endpoint doesn't rely on that
    no_create = {**db.get_principal(SEEDED_IDS["analyst"]), "permissions": ["research.read"]}
    monkeypatch.setattr(db, "get_principal", lambda _uid: no_create)
    r = _add("analyst", "AMZN")
    assert r.status_code == 403
    assert r.json() == {"detail": "Missing permission: tickers.create"}
    assert scrapes == [] and db.get_tracked_ticker("AMZN") is None
    assert _add("analyst", "MU").status_code == 201   # tracked already: fine


def test_add_twice_is_409():
    r = _add("analyst", "NVDA")
    assert r.status_code == 409
    assert r.json() == {"detail": "NVDA is already on this group's list"}


@pytest.mark.parametrize("symbol", ["", "nv da", "../etc", "A" * 16, "<script>"])
def test_add_rejects_invalid_symbols(scrapes, symbol):
    assert _add("analyst", symbol).status_code == 422
    assert scrapes == []


# ── Removing ───────────────────────────────────────────────────────────────────

def test_remove_only_touches_this_group():
    assert _remove("analyst", "nvda").status_code == 204
    assert "NVDA" not in _on_list(ALPHA_ID)
    assert "NVDA" in _on_list(BETA_ID)
    assert db.get_tracked_ticker("NVDA") is not None   # shared data stays


def test_remove_a_ticker_not_on_the_list_is_404():
    r = _remove("analyst", "MU")
    assert r.status_code == 404
    assert r.json() == {"detail": "MU is not on this group's list"}


# ── db helpers ─────────────────────────────────────────────────────────────────

def test_user_client_needs_the_publishable_key(monkeypatch):
    from core.config import settings
    monkeypatch.setattr(settings, "supabase_publishable_key", "")
    with pytest.raises(RuntimeError, match="SUPABASE_PUBLISHABLE_KEY"):
        db.user_client("token")
