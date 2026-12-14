"""
routers/groups.py: group watchlists (issue #9), against local Supabase.

The database side (RLS, no direct writes) is in supabase/tests/03_group_tickers.sql.
These check the API: who may read and edit which group's list, that reads run
as the user, and that new symbols are tracked once. seed.sql's lists:
Alpha has NVDA (analyst@) and ASML (pm@); Beta has NVDA and AAPL (analyst2@).
"""

import pytest
from postgrest.exceptions import APIError

import db.supabase as db
from routers import groups, research
from tests.helpers import ALPHA_ID, BETA_ID, SEEDED_IDS, auth_header, client_for, token_for


@pytest.fixture(autouse=True)
def _restore(restore_tickers):
    """Every test here may change the watchlists; put them back afterwards."""
    groups.clear_removed()
    yield
    groups.clear_removed()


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
    ("admin", 200, False),      # View-as: reads every group, edits none
    ("analyst2", 403, False),   # Beta can't see Alpha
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


def test_admin_reads_beta_too():
    r = _list("admin", BETA_ID)
    assert r.status_code == 200
    assert {t["ticker"] for t in r.json()} == {"NVDA", "AAPL"}


# ── Listing the teams ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("name, code", [
    ("admin", 200), ("pm", 403), ("analyst", 403), ("analyst2", 403), ("viewer", 403),
])
def test_listing_every_team_needs_groups_read_all(name, code):
    r = _call("GET", "/api/groups", name)
    assert r.status_code == code
    if code == 200:
        assert {(g["slug"], g["id"]) for g in r.json()} >= {("alpha", ALPHA_ID), ("beta", BETA_ID)}
        assert set(r.json()[0]) == {"id", "slug", "name"}      # no members, no market data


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
    amzn = db.get_tracked_ticker("AMZN")
    assert (amzn["added_by"], amzn["added_by_user_id"]) == ("pm@kancil.test", SEEDED_IDS["pm"])


def test_add_a_new_symbol_needs_tickers_create(scrapes, monkeypatch):
    # Every group member has tickers.create in the real matrix, so the lookup is
    # replaced to check the endpoint doesn't rely on that
    no_create = {**db.get_principal(SEEDED_IDS["analyst"]), "permissions": ["research.read"]}
    monkeypatch.setattr(db, "get_principal", lambda _uid: no_create)
    r = _add("analyst", "AMZN")
    assert r.status_code == 403
    assert r.json() == {
        "detail": "'AMZN' isn't tracked yet, and adding tickers needs tickers.create"}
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


# ── Undo ───────────────────────────────────────────────────────────────────────

def _restore_call(name: str, ticker: str, group: str = ALPHA_ID):
    return _call("POST", f"/api/groups/{group}/tickers/{ticker}/restore", name)


def _row(group: str, ticker: str) -> dict:
    return db.get_client().table("group_tickers").select("*").eq(
        "group_id", group).eq("ticker", ticker).single().execute().data


def test_undo_puts_the_ticker_back_with_its_original_attribution():
    before = _row(ALPHA_ID, "NVDA")                        # added by analyst@
    assert _remove("pm", "NVDA").status_code == 204        # removed by someone else
    r = _restore_call("pm", "NVDA")
    assert r.status_code == 201
    after = _row(ALPHA_ID, "NVDA")
    assert after["added_by_user_id"] == SEEDED_IDS["analyst"] == before["added_by_user_id"]
    assert after["added_by"] == "analyst@kancil.test"
    assert after["added_at"] == before["added_at"]
    assert r.json()["added_by_user_id"] == SEEDED_IDS["analyst"]


def test_undo_only_works_once():
    _remove("pm", "NVDA")
    assert _restore_call("pm", "NVDA").status_code == 201
    assert _restore_call("pm", "NVDA").status_code == 404


def test_undo_without_a_remove_is_404():
    r = _restore_call("pm", "NVDA")
    assert r.status_code == 404
    assert r.json() == {"detail": "Nothing to undo for NVDA"}


def test_undo_expires(monkeypatch):
    now = [9000.0]
    monkeypatch.setattr(groups.time, "monotonic", lambda: now[0])
    _remove("pm", "NVDA")
    now[0] += groups.UNDO_TTL_SECONDS + 1
    assert _restore_call("pm", "NVDA").status_code == 404
    assert "NVDA" not in _on_list(ALPHA_ID)


def test_undo_after_someone_added_it_again_is_409(scrapes):
    _remove("pm", "NVDA")
    assert _add("pm", "NVDA").status_code == 201
    assert _restore_call("pm", "NVDA").status_code == 409


def _failing_restore(code: str):
    def fail(*_a, **_k):
        raise APIError({"message": "boom", "code": code, "details": None, "hint": None})
    return fail


def test_undo_can_be_retried_after_a_failed_restore(monkeypatch):
    _remove("pm", "NVDA")
    real = db.restore_group_ticker
    monkeypatch.setattr(db, "restore_group_ticker", _failing_restore("08006"))
    with pytest.raises(APIError):
        _restore_call("pm", "NVDA")
    monkeypatch.setattr(db, "restore_group_ticker", real)
    assert _restore_call("pm", "NVDA").status_code == 201


def test_undo_of_a_deleted_ticker_is_404(monkeypatch):
    _remove("pm", "NVDA")
    monkeypatch.setattr(db, "restore_group_ticker", _failing_restore("23503"))
    r = _restore_call("pm", "NVDA")
    assert r.status_code == 404
    assert r.json() == {"detail": "NVDA can't be restored any more"}
    assert ("%s" % ALPHA_ID, "NVDA") not in groups._removed


def test_undo_is_per_group():
    _remove("pm", "NVDA")                                  # Alpha's
    assert _restore_call("analyst2", "NVDA", BETA_ID).status_code == 404


def test_undo_needs_edit_rights_on_the_group():
    _remove("pm", "NVDA")
    assert _restore_call("analyst2", "NVDA").status_code == 403    # Beta analyst, Alpha list
    assert _restore_call("admin", "NVDA").status_code == 403       # View-as is read-only
    assert "NVDA" not in _on_list(ALPHA_ID)


# ── db helpers ─────────────────────────────────────────────────────────────────

def test_user_client_needs_the_publishable_key(monkeypatch):
    from core.config import settings
    monkeypatch.setattr(settings, "supabase_publishable_key", "")
    with pytest.raises(RuntimeError, match="SUPABASE_PUBLISHABLE_KEY"):
        db.user_client("token")


# ── Dashboard ──────────────────────────────────────────────────────────────────
# Prices and earnings dates come from yfinance (external), so those are
# replaced. Sentiment and news are read from the seeded database.

class FakeYfinance:
    """Prices and earnings dates; records the calls."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.periods: list[str] = []
        # What the real get_raw_price_df does when yfinance fails or has too few
        # rows: it catches the error and returns None
        self.broken = False
        self.closes = [100.0, 102.0]

    def price_df(self, ticker, period="6mo"):
        import pandas as pd
        self.calls.append(("price", ticker))
        self.periods.append(period)
        if self.broken:
            return None
        return pd.DataFrame({"close": self.closes})

    def earnings(self, tickers, days_ahead=90):
        self.calls.append(("earnings", tickers[0]))
        return [{"ticker": tickers[0], "earnings_date": "2026-12-05", "days_to_earnings": 6}]


@pytest.fixture
def yfinance(monkeypatch) -> FakeYfinance:
    import services.market_service as market_service
    fake = FakeYfinance()
    groups.clear_snapshot_cache()
    monkeypatch.setattr(market_service, "get_raw_price_df", fake.price_df)
    monkeypatch.setattr(market_service, "get_upcoming_earnings", fake.earnings)
    yield fake
    groups.clear_snapshot_cache()


def _dashboard(name: str, group: str = ALPHA_ID):
    return _call("GET", f"/api/groups/{group}/dashboard", name)


@pytest.mark.parametrize("name, code", [
    ("pm", 200), ("analyst", 200), ("admin", 200),
    ("analyst2", 403), ("viewer", 403),
])
def test_dashboard_access(yfinance, name, code):
    assert _dashboard(name).status_code == code


def test_dashboard_rows_carry_market_data(yfinance):
    import services.sentiment_service as sentiment_service
    body = _dashboard("analyst").json()
    rows = {t["ticker"]: t for t in body["tickers"]}
    assert rows.keys() == {"NVDA", "ASML"}
    nvda = rows["NVDA"]
    assert nvda["added_by"] == "analyst@kancil.test"
    assert nvda["snapshot"] == {
        "price": 102.0, "change_pct": 0.02,
        # straight from the seeded sentiments table
        "sentiment_7d": sentiment_service.get_latest_sentiment_score("NVDA", days=7),
        "next_earnings": "2026-12-05", "days_to_earnings": 6,
    }


def test_dashboard_news_is_the_teams_newest_first_without_duplicates(yfinance):
    news = _dashboard("pm").json()["news"]
    assert news, "seed.sql has recent articles on NVDA and ASML"
    ids = [a["id"] for a in news]
    assert len(ids) == len(set(ids))
    stamps = [a["timestamp"] for a in news]
    assert stamps == sorted(stamps, reverse=True)
    assert all({"NVDA", "ASML"} & set(a["tickers"]) for a in news)


def test_an_article_about_several_of_the_teams_tickers_lists_them_all(yfinance):
    # seed.sql article 5 is tagged ASML and NVDA; each ticker's own query returns
    # it with only that ticker, so the rows have to be merged
    news = {a["id"]: a for a in _dashboard("pm").json()["news"]}
    assert news["5"]["tickers"] == ["ASML", "NVDA"]


def test_every_ticker_has_its_own_news_not_just_the_newest_overall(yfinance):
    news = _dashboard("pm").json()["news"]
    for symbol in ("NVDA", "ASML"):
        assert any(symbol in a["tickers"] for a in news)
    assert len(news) > 6, "more than the page shows, so selecting a ticker can filter"


def test_merge_news_combines_tickers_and_averages_sentiment():
    row = {"id": "1", "title": "t", "url": "u", "source": "s", "timestamp": "2026-12-01",
           "confidence": 0.9}
    merged = groups.merge_news({
        "NVDA": [{**row, "tickers": ["NVDA"], "sentiment": 0.5, "affected": "NVDA"}],
        "ASML": [{**row, "tickers": ["ASML"], "sentiment": -0.1, "affected": "ASML"}],
    })
    assert len(merged) == 1
    assert merged[0].tickers == ["ASML", "NVDA"]
    assert merged[0].sentiment == 0.2
    assert merged[0].sentiment_by_ticker == {"NVDA": 0.5, "ASML": -0.1}
    assert merged[0].affected is None


def test_dashboard_reads_the_list_as_the_caller(yfinance, monkeypatch):
    tokens = []
    real = db.list_group_tickers

    def spy(access_token, group_id):
        tokens.append(access_token)
        return real(access_token, group_id)

    monkeypatch.setattr(db, "list_group_tickers", spy)
    assert _dashboard("analyst").status_code == 200
    assert tokens == [token_for("analyst")]


def test_snapshots_are_shared_across_groups_and_cached(yfinance):
    _dashboard("analyst")                      # Alpha: NVDA, ASML
    _dashboard("analyst2", BETA_ID)            # Beta: NVDA again, AAPL
    _dashboard("analyst")
    prices = sorted(t for kind, t in yfinance.calls if kind == "price")
    assert prices == ["AAPL", "ASML", "NVDA"]


def test_snapshot_cache_expires(yfinance, monkeypatch):
    now = [5000.0]
    monkeypatch.setattr(groups.time, "monotonic", lambda: now[0])
    _dashboard("analyst")
    now[0] += groups.SNAPSHOT_TTL_SECONDS + 1
    _dashboard("analyst")
    assert sorted(t for kind, t in yfinance.calls if kind == "price") == [
        "ASML", "ASML", "NVDA", "NVDA"]


def test_a_failed_lookup_leaves_its_fields_empty(yfinance):
    yfinance.broken = True
    r = _dashboard("analyst")
    assert r.status_code == 200
    for row in r.json()["tickers"]:
        assert row["snapshot"]["price"] is None and row["snapshot"]["change_pct"] is None
        assert row["snapshot"]["next_earnings"] == "2026-12-05"   # other lookups still ran


def test_a_snapshot_without_a_price_is_not_cached(yfinance):
    yfinance.broken = True
    _dashboard("analyst")
    yfinance.broken = False                    # yfinance recovers
    rows = _dashboard("analyst").json()["tickers"]
    assert all(r["snapshot"]["price"] == 102.0 for r in rows)
    assert len([c for c in yfinance.calls if c[0] == "price"]) == 4   # 2 tickers, tried twice


def test_prices_ask_for_enough_history_to_have_two_closes(yfinance):
    _dashboard("analyst")
    assert set(yfinance.periods) == {"1mo"}


def test_a_nan_close_does_not_break_the_dashboard(yfinance):
    yfinance.closes = [100.0, 102.0, float("nan")]
    r = _dashboard("analyst")
    assert r.status_code == 200
    assert {t["snapshot"]["price"] for t in r.json()["tickers"]} == {102.0}
    assert {t["snapshot"]["change_pct"] for t in r.json()["tickers"]} == {0.02}


def test_only_nan_closes_leave_the_price_empty(yfinance):
    yfinance.closes = [float("nan"), float("nan")]
    r = _dashboard("analyst")
    assert r.status_code == 200
    assert {t["snapshot"]["price"] for t in r.json()["tickers"]} == {None}


def test_an_empty_list_makes_no_market_calls(yfinance):
    db.get_client().table("group_tickers").delete().eq("group_id", ALPHA_ID).execute()
    assert _dashboard("analyst").json() == {"tickers": [], "news": []}
    assert yfinance.calls == []
