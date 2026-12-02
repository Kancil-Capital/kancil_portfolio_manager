"""
Adding a ticker the firm doesn't track yet (issue #13): the symbol is validated,
creation is idempotent (one row, one scrape) and capped per user per day.
The DB, yfinance and the scraper are faked.
"""

import threading
from datetime import date

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

import db.supabase as supabase_db
import routers.research as research
from core import ticker_quota
from core.auth import get_current_user
from core.config import settings

USER = {"sub": "user-1", "email": "a@kancil.test"}
OTHER = {"sub": "user-2", "email": "b@kancil.test"}


@pytest.fixture(autouse=True)
def clean_quota(monkeypatch):
    ticker_quota.clear()
    monkeypatch.setattr(settings, "new_tickers_per_user_per_day", 2)
    yield
    ticker_quota.clear()


class FakeWorld:
    """tracked_tickers with real on-conflict-do-nothing semantics, plus counters."""

    def __init__(self, monkeypatch, existing=(), known=("NVDA", "AAPL", "MSFT", "TSLA")):
        self.rows = {t: {"ticker": t, "name": t, "sentiment_ready": True} for t in existing}
        self.known = set(known)
        self.scrapes: list[str] = []
        self.inserts = 0
        self.lock = threading.Lock()
        self.before_insert = lambda: None
        monkeypatch.setattr(research.db, "get_tracked_ticker", self.get)
        monkeypatch.setattr(research.db, "insert_tracked_ticker", self.insert)
        monkeypatch.setattr(research.market_service, "get_ticker_info", self.info)
        monkeypatch.setattr(research, "trigger_ondemand_scrape", self.scrapes.append)
        monkeypatch.setattr(research.ticker_cache, "add", lambda t: None)

    def get(self, t):
        return dict(self.rows[t]) if t in self.rows else None

    def info(self, t):
        return {"longName": f"{t} Inc"} if t in self.known else None

    def insert(self, ticker, **fields):
        self.before_insert()
        with self.lock:
            self.inserts += 1
            if ticker in self.rows:
                return False
            self.rows[ticker] = {"ticker": ticker, "sentiment_ready": False, **fields}
            return True


# ── Symbol validation ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, symbol", [
    ("nvda", "NVDA"), ("BRK.B", "BRK.B"), ("^gspc", "^GSPC"), ("EURUSD=X", "EURUSD=X"),
    ("btc-usd", "BTC-USD"), ("7203.T", "7203.T"), ("A" * 15, "A" * 15),
])
def test_valid_symbols(raw, symbol):
    assert research._symbol(raw) == symbol


@pytest.mark.parametrize("raw", [
    "", "A" * 16, ".NVDA", "-NVDA", "=X", "NV DA", "NVDA/", "NV^DA", "NVDA\n", "N%VDA",
    "<script>", "ÄPPL",
])
def test_invalid_symbols(raw):
    with pytest.raises(HTTPException) as e:
        research._symbol(raw)
    assert e.value.status_code == 422


def test_research_endpoints_reject_bad_symbols_before_touching_the_db(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("the DB shouldn't be reached")
    monkeypatch.setattr(research.db, "get_tracked_ticker", boom)
    app = FastAPI()
    app.include_router(research.router)
    app.dependency_overrides[get_current_user] = lambda: USER
    client = TestClient(app)
    for path in ["/api/research/NV%20DA", "/api/research/NV%20DA/sentiment",
                 "/api/research/NV%20DA/sentiment-status"]:
        assert client.get(path).status_code == 422, path


# ── Creating a ticker ──────────────────────────────────────────────────────────

def test_tracked_ticker_is_returned_without_a_scrape_or_a_slot(monkeypatch):
    world = FakeWorld(monkeypatch, existing=["NVDA"])
    for _ in range(5):
        assert research._get_or_create_ticker("NVDA", USER)["ticker"] == "NVDA"
    assert world.scrapes == [] and world.inserts == 0


def test_new_ticker_is_created_and_scraped_once(monkeypatch):
    world = FakeWorld(monkeypatch)
    row = research._get_or_create_ticker("NVDA", USER)
    assert row["status"] == "tracking" and row["added_by"] == USER["email"]
    assert world.rows["NVDA"]["added_by"] == USER["email"]
    assert world.scrapes == ["NVDA"]


def test_unknown_symbol_404s_without_using_a_slot(monkeypatch):
    world = FakeWorld(monkeypatch)
    for _ in range(3):
        with pytest.raises(HTTPException) as e:
            research._get_or_create_ticker("ZZZZ", USER)
        assert e.value.status_code == 404
    research._get_or_create_ticker("NVDA", USER)
    research._get_or_create_ticker("AAPL", USER)
    assert world.scrapes == ["NVDA", "AAPL"]


def test_missing_user_id_is_refused(monkeypatch):
    FakeWorld(monkeypatch)
    with pytest.raises(HTTPException) as e:
        research._get_or_create_ticker("NVDA", {"email": "a@kancil.test"})
    assert e.value.status_code == 403


def test_concurrent_first_visits_make_one_row_and_one_scrape(monkeypatch):
    world = FakeWorld(monkeypatch)
    # Hold every request at the insert until all of them got past "not tracked yet"
    barrier = threading.Barrier(4)
    world.before_insert = barrier.wait
    results, errors = [], []

    def visit(user):
        try:
            results.append(research._get_or_create_ticker("NVDA", user))
        except Exception as e:  # pragma: no cover - surfaced by the assert below
            errors.append(e)

    threads = [threading.Thread(target=visit, args=(u,)) for u in (USER, USER, OTHER, OTHER)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)

    assert errors == []
    assert len(results) == 4 and all(r["ticker"] == "NVDA" for r in results)
    assert world.inserts == 4 and world.scrapes == ["NVDA"]
    # Only the request that created the row kept its slot
    assert sum(ticker_quota._used(u["sub"], ticker_quota._today()) for u in (USER, OTHER)) == 1


def test_a_failed_insert_gives_the_slot_back(monkeypatch):
    world = FakeWorld(monkeypatch)

    def fail():
        raise RuntimeError("db down")
    world.before_insert = fail
    for _ in range(3):
        with pytest.raises(RuntimeError):
            research._get_or_create_ticker("NVDA", USER)
    assert ticker_quota._used(USER["sub"], ticker_quota._today()) == 0


def test_row_deleted_between_conflict_and_reread_is_a_409(monkeypatch):
    world = FakeWorld(monkeypatch)
    monkeypatch.setattr(research.db, "insert_tracked_ticker", lambda ticker, **f: False)
    with pytest.raises(HTTPException) as e:
        research._get_or_create_ticker("NVDA", USER)
    assert e.value.status_code == 409 and world.scrapes == []


# ── Daily cap ──────────────────────────────────────────────────────────────────

def test_cap_stops_new_tickers_but_not_tracked_ones(monkeypatch):
    world = FakeWorld(monkeypatch, existing=["MSFT"])
    research._get_or_create_ticker("NVDA", USER)
    research._get_or_create_ticker("AAPL", USER)
    with pytest.raises(HTTPException) as e:
        research._get_or_create_ticker("TSLA", USER)
    assert e.value.status_code == 429 and "2 new tickers a day" in e.value.detail
    assert "TSLA" not in world.rows and world.scrapes == ["NVDA", "AAPL"]
    # Tracked tickers still open, and other people have their own slots
    assert research._get_or_create_ticker("MSFT", USER)["ticker"] == "MSFT"
    assert research._get_or_create_ticker("TSLA", OTHER)["ticker"] == "TSLA"


def test_deleting_a_ticker_does_not_free_a_slot(monkeypatch):
    world = FakeWorld(monkeypatch)
    research._get_or_create_ticker("NVDA", USER)
    world.rows.pop("NVDA")
    research._get_or_create_ticker("NVDA", USER)
    world.rows.pop("NVDA")
    with pytest.raises(HTTPException) as e:
        research._get_or_create_ticker("NVDA", USER)
    assert e.value.status_code == 429


def test_quota_take_and_give_back():
    assert ticker_quota.take("u") and ticker_quota.take("u")
    assert not ticker_quota.take("u")
    ticker_quota.give_back("u")
    assert ticker_quota.take("u")
    assert not ticker_quota.take("u")


def test_give_back_never_goes_below_zero():
    ticker_quota.give_back("u")
    assert ticker_quota.take("u") and ticker_quota.take("u") and not ticker_quota.take("u")


def test_quota_resets_on_a_new_utc_day(monkeypatch):
    monkeypatch.setattr(ticker_quota, "_today", lambda: date(2026, 12, 1))
    assert ticker_quota.take("u") and ticker_quota.take("u") and not ticker_quota.take("u")
    monkeypatch.setattr(ticker_quota, "_today", lambda: date(2026, 12, 2))
    assert ticker_quota.take("u")


# ── DB layer ───────────────────────────────────────────────────────────────────

class FakeTable:
    def __init__(self, data):
        self.data, self.calls = data, []

    def upsert(self, row, **kwargs):
        self.calls.append((row, kwargs))
        return self

    def execute(self):
        return self


@pytest.mark.parametrize("returned, created", [([{"ticker": "NVDA"}], True), ([], False)])
def test_insert_tracked_ticker_does_nothing_on_conflict(monkeypatch, returned, created):
    table = FakeTable(returned)
    monkeypatch.setattr(supabase_db, "get_client",
                        lambda: type("C", (), {"table": lambda self, name: table})())
    assert supabase_db.insert_tracked_ticker("NVDA", added_by="a@kancil.test") is created
    row, kwargs = table.calls[0]
    assert kwargs == {"on_conflict": "ticker", "ignore_duplicates": True}
    assert row["ticker"] == "NVDA" and row["status"] == "tracking"
