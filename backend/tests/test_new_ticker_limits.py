"""
Adding a ticker the firm doesn't track yet (issue #13): the symbol is validated,
creation is idempotent (one row, one scrape) and capped per user per day.

Against local Supabase: tickers are really inserted (restore_tickers removes
them afterwards). yfinance and the scraper are external, so they're replaced.
"""

import threading
from datetime import date
from functools import cache

import pytest
from fastapi import HTTPException

import db.supabase as db
import routers.research as research
from core import ticker_quota
from core.authz import Principal, _parse_principal
from core.config import settings
from tests.helpers import SEEDED_IDS, auth_header, client_for, token_for

# Symbols yfinance "knows" in these tests; none of them is in seed.sql
KNOWN = {"ZZA", "ZZB", "ZZC", "ZZD"}


@cache
def principal(name: str) -> Principal:
    """A seeded user's principal, as the database reports it."""
    return _parse_principal(db.get_principal(SEEDED_IDS[name]), f"{name}@kancil.test")


def used(name: str) -> int:
    return ticker_quota._used(SEEDED_IDS[name], ticker_quota._today())


@pytest.fixture(autouse=True)
def clean_quota(monkeypatch, restore_tickers):
    ticker_quota.clear()
    monkeypatch.setattr(settings, "new_tickers_per_user_per_day", 2)
    yield
    ticker_quota.clear()


@pytest.fixture
def scrapes(monkeypatch) -> list[str]:
    """Replaces yfinance (knows KNOWN only) and the scrape; returns scraped symbols."""
    calls: list[str] = []
    monkeypatch.setattr(research.market_service, "get_ticker_info",
                        lambda t: {"longName": f"{t} Inc"} if t in KNOWN else None)
    monkeypatch.setattr(research, "trigger_ondemand_scrape", calls.append)
    return calls


def create(ticker: str, name: str = "analyst") -> dict:
    return research._get_or_create_ticker(ticker, principal(name))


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
        raise AssertionError("the database shouldn't be reached")
    monkeypatch.setattr(research.db, "get_tracked_ticker", boom)
    client = client_for(research.router)
    headers = auth_header(token_for("analyst"))
    for path in ["/api/research/NV%20DA", "/api/research/NV%20DA/sentiment",
                 "/api/research/NV%20DA/sentiment-status"]:
        assert client.get(path, headers=headers).status_code == 422, path


# ── Creating a ticker ──────────────────────────────────────────────────────────

def test_tracked_ticker_is_returned_without_a_scrape_or_a_slot(scrapes):
    for _ in range(5):
        assert create("NVDA")["name"] == "NVIDIA Corporation"     # from seed.sql
    assert scrapes == [] and used("analyst") == 0


def test_new_ticker_is_created_and_scraped_once(scrapes):
    row = create("ZZA")
    assert row["status"] == "tracking" and row["added_by"] == "analyst@kancil.test"
    stored = db.get_tracked_ticker("ZZA")
    assert (stored["name"], stored["added_by"], stored["added_by_user_id"]) == (
        "ZZA Inc", "analyst@kancil.test", SEEDED_IDS["analyst"])
    assert scrapes == ["ZZA"]
    create("ZZA")
    assert scrapes == ["ZZA"]


def test_unknown_symbol_404s_without_using_a_slot(scrapes):
    for _ in range(3):
        with pytest.raises(HTTPException) as e:
            create("ZZZZ")
        assert e.value.status_code == 404
    create("ZZA")
    create("ZZB")
    assert scrapes == ["ZZA", "ZZB"]


def test_adding_a_ticker_needs_tickers_create(scrapes):
    with pytest.raises(HTTPException) as e:
        create("ZZA", "viewer")
    assert e.value.status_code == 403 and "tickers.create" in e.value.detail
    assert db.get_tracked_ticker("ZZA") is None and scrapes == [] and used("viewer") == 0
    # …but a Viewer can still open tickers the firm already tracks
    assert create("MU", "viewer")["ticker"] == "MU"


def test_concurrent_first_visits_make_one_row_and_one_scrape(scrapes, monkeypatch):
    # Hold every request at the insert until all of them have seen "not tracked
    # yet"; then the real insert … on conflict do nothing decides the race
    barrier = threading.Barrier(4)
    real_insert = db.insert_tracked_ticker
    inserts = []

    def insert_together(ticker, **fields):
        barrier.wait(timeout=10)
        created = real_insert(ticker, **fields)
        inserts.append(created)
        return created

    monkeypatch.setattr(db, "insert_tracked_ticker", insert_together)
    results, errors = [], []

    def visit(name):
        try:
            results.append(create("ZZA", name))
        except Exception as e:  # pragma: no cover - surfaced by the assert below
            errors.append(e)

    visitors = ("analyst", "analyst", "pm", "pm")
    threads = [threading.Thread(target=visit, args=(n,)) for n in visitors]
    for t in threads:
        t.start()
    for t in threads:
        t.join(15)

    assert errors == []
    assert len(results) == 4 and all(r["ticker"] == "ZZA" for r in results)
    assert sorted(inserts) == [False, False, False, True]
    assert scrapes == ["ZZA"]
    assert used("analyst") + used("pm") == 1     # only the request that created it


def test_a_failed_insert_gives_the_slot_back(scrapes, monkeypatch):
    # A database outage can't be produced on demand, so the insert is replaced
    def down(*a, **k):
        raise RuntimeError("db down")
    monkeypatch.setattr(db, "insert_tracked_ticker", down)
    for _ in range(3):
        with pytest.raises(RuntimeError):
            create("ZZA")
    assert used("analyst") == 0


def test_row_deleted_between_conflict_and_reread_is_a_409(scrapes, monkeypatch):
    # The window between the conflict and the re-read can't be hit on demand
    monkeypatch.setattr(db, "insert_tracked_ticker", lambda ticker, **f: False)
    with pytest.raises(HTTPException) as e:
        create("ZZA")
    assert e.value.status_code == 409 and scrapes == []


# ── Daily cap ──────────────────────────────────────────────────────────────────

def test_cap_stops_new_tickers_but_not_tracked_ones(scrapes):
    create("ZZA")
    create("ZZB")
    with pytest.raises(HTTPException) as e:
        create("ZZC")
    assert e.value.status_code == 429 and "2 new tickers a day" in e.value.detail
    assert db.get_tracked_ticker("ZZC") is None and scrapes == ["ZZA", "ZZB"]
    # Tracked tickers still open, and other people have their own slots
    assert create("MU")["ticker"] == "MU"
    assert create("ZZC", "pm")["ticker"] == "ZZC"


def test_over_the_cap_does_no_yfinance_lookup(scrapes, monkeypatch):
    lookups = []
    real = research.market_service.get_ticker_info
    monkeypatch.setattr(research.market_service, "get_ticker_info",
                        lambda t: lookups.append(t) or real(t))
    create("ZZA"), create("ZZB")                        # the whole daily cap
    lookups.clear()
    for _ in range(3):                                  # the page retries
        with pytest.raises(HTTPException) as e:
            create("ZZC")
        assert e.value.status_code == 429
    assert lookups == []


def test_a_typo_over_the_cap_is_still_a_429_not_a_404(scrapes):
    create("ZZA"), create("ZZB")
    with pytest.raises(HTTPException) as e:
        create("NOTREAL")
    assert e.value.status_code == 429


def test_deleting_a_ticker_does_not_free_a_slot(scrapes):
    create("ZZA")
    db.delete_tracked_ticker("ZZA")
    create("ZZA")
    db.delete_tracked_ticker("ZZA")
    with pytest.raises(HTTPException) as e:
        create("ZZA")
    assert e.value.status_code == 429


def test_quota_take_and_give_back():
    day = ticker_quota.take("u")
    assert day and ticker_quota.take("u")
    assert not ticker_quota.take("u")
    ticker_quota.give_back("u", day)
    assert ticker_quota.take("u")
    assert not ticker_quota.take("u")


def test_give_back_never_goes_below_zero():
    ticker_quota.give_back("u", ticker_quota._today())
    assert ticker_quota.take("u") and ticker_quota.take("u") and not ticker_quota.take("u")


def test_has_room_does_not_use_a_slot():
    assert ticker_quota.has_room("u") and ticker_quota.has_room("u") and ticker_quota.has_room("u")
    assert ticker_quota.take("u") and ticker_quota.take("u")
    assert not ticker_quota.has_room("u")


def test_a_slot_charged_yesterday_is_not_returned_to_today(monkeypatch):
    # take() just before midnight UTC, the insert fails just after
    monkeypatch.setattr(ticker_quota, "_today", lambda: date(2026, 12, 1))
    yesterday = ticker_quota.take("u")
    monkeypatch.setattr(ticker_quota, "_today", lambda: date(2026, 12, 2))
    assert ticker_quota.take("u")                       # today's first slot
    ticker_quota.give_back("u", yesterday)              # must not touch today's count
    assert ticker_quota.take("u") and not ticker_quota.take("u")   # cap is 2: both used


def test_quota_resets_on_a_new_utc_day(monkeypatch):
    monkeypatch.setattr(ticker_quota, "_today", lambda: date(2026, 12, 1))
    assert ticker_quota.take("u") and ticker_quota.take("u") and not ticker_quota.take("u")
    monkeypatch.setattr(ticker_quota, "_today", lambda: date(2026, 12, 2))
    assert ticker_quota.take("u")


# ── DB layer ───────────────────────────────────────────────────────────────────

def test_insert_tracked_ticker_does_nothing_on_conflict():
    assert db.insert_tracked_ticker("ZZA", added_by="a@kancil.test", name="first") is True
    assert db.insert_tracked_ticker("ZZA", added_by="b@kancil.test", name="second") is False
    row = db.get_tracked_ticker("ZZA")
    assert (row["added_by"], row["name"], row["status"]) == ("a@kancil.test", "first", "tracking")
