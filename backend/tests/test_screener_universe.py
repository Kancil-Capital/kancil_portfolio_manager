"""
Universe builder: pages through yf.screen, keeps allow-listed exchanges, keeps one
listing per company (home exchange first) and maps quotes to universe rows.
yf.screen and the DB are faked.
"""

import time
from datetime import date

import pytest

import db.supabase as db
from screener import universe
from screener.config_loader import load_config

EXCHANGES = ["LSE", "NYQ", "NMS"]
NOW = int(time.time())


def quote(symbol, exchange, name, cap=1e9, adv=1e6, **extra):
    return {"symbol": symbol, "exchange": exchange, "longName": name, "marketCap": cap,
            "averageDailyVolume3Month": adv, "quoteType": "EQUITY",
            "regularMarketTime": NOW, **extra}


def fake_screen(pages_by_region):
    calls = []

    def screen(query, size, offset, **_):
        region = "gb" if "'gb'" in str(query.to_dict()) else "us"
        calls.append((region, offset))
        quotes = pages_by_region[region]
        return {"quotes": quotes[offset:offset + size], "total": len(quotes)}
    return screen, calls


def test_fetch_quotes_pages_until_total():
    screen, calls = fake_screen({"us": [quote(f"T{i}", "NYQ", f"Co {i}") for i in range(5)]})
    assert len(universe.fetch_quotes("Energy", "us", 2, screen)) == 5
    assert calls == [("us", 0), ("us", 2), ("us", 4)]


@pytest.mark.parametrize("exchange, quote_type, kept", [
    ("NYQ", "EQUITY", True), ("LSE", "EQUITY", True), ("PNK", "EQUITY", False),
    ("IOB", "EQUITY", False), ("CXE", "EQUITY", False), ("NYQ", "ETF", False),
])
def test_keep_listing(exchange, quote_type, kept):
    q = quote("X", exchange, "X") | {"quoteType": quote_type}
    assert universe.keep_listing(q, EXCHANGES) is kept


@pytest.mark.parametrize("symbol, exchange, kept", [
    ("BP.L", "LSE", True), ("0R2Q.L", "LSE", False),  # IOB line tagged LSE
    ("GLOP-PA", "NYQ", False), ("XYZ-P", "NYQ", False), ("BRK-B", "NYQ", True),
])
def test_keep_listing_drops_iob_codes_and_preferred_shares(symbol, exchange, kept):
    assert universe.keep_listing(quote(symbol, exchange, "X"), EXCHANGES) is kept


def test_company_key_ignores_legal_suffixes():
    assert universe.company_key(quote("BP.L", "LSE", "BP p.l.c.")) == "bp"
    assert universe.company_key(quote("BP", "NYQ", "BP PLC")) == "bp"
    assert universe.company_key({"symbol": "ZZ"}) == "zz"


def test_one_per_company_prefers_home_exchange_then_market_cap():
    quotes = [
        quote("BP", "NYQ", "BP p.l.c.", cap=1.1e11),           # ADR
        quote("BP-A.L", "LSE", "BP p.l.c.", cap=None, adv=6e3),  # preference shares
        quote("BP.L", "LSE", "BP p.l.c.", cap=8.7e10),
        quote("XOM", "NYQ", "Exxon Mobil Corporation"),
    ]
    kept = {q["symbol"] for q in universe.one_per_company(quotes, EXCHANGES)}
    assert kept == {"BP.L", "XOM"}


@pytest.mark.parametrize("traded, expected", [
    (int(time.mktime(date.today().timetuple())), "active"),
    (int(time.mktime(date(2020, 1, 1).timetuple())), "inactive"),
    (None, "unknown"),
])
def test_listing_status(traded, expected):
    assert universe.listing_status({"regularMarketTime": traded}) == expected


def test_to_row_maps_quote_fields():
    q = quote("SHEL.L", "LSE", "Shell plc", cap=2.1e11, currency="GBp",
              financialCurrency="USD", regularMarketPrice=3757.5,
              firstTradeDateMilliseconds=-252322200000) | {"_region": "gb", "_sector": "Energy"}
    row = universe.to_row(q, "2026-C1")
    assert row["region"] == "gb" and row["sector"] == "Energy"
    assert row["currency"] == "GBp" and row["financial_currency"] == "USD"
    assert row["first_trade_date"] == "1962-01-02"  # before 1970 works too
    assert row["listing_status"] == "active"


def test_build_universe_combines_regions_and_dedupes():
    screen, _ = fake_screen({
        "us": [quote("BP", "NYQ", "BP p.l.c."), quote("XOM", "NYQ", "Exxon"),
               quote("PCCYF", "PNK", "PetroChina")],
        "gb": [quote("BP.L", "LSE", "BP p.l.c."), quote("0R2V.L", "IOB", "Apple")],
    })
    rows = universe.build_universe(load_config(), screen)
    assert {(r["ticker"], r["region"]) for r in rows} == {("BP.L", "gb"), ("XOM", "us")}


def test_run_universe_build_stores_rows_but_not_an_empty_result(monkeypatch):
    stored = []
    monkeypatch.setattr(universe.db, "replace_screener_universe",
                        lambda cycle, rows: stored.append((cycle, rows)))
    monkeypatch.setattr(universe, "build_universe", lambda cfg: [])
    assert universe.run_universe_build(load_config()) == 0 and stored == []

    monkeypatch.setattr(universe, "build_universe", lambda cfg: [{"ticker": "XOM"}])
    assert universe.run_universe_build(load_config()) == 1
    assert stored == [(load_config().cycle, [{"ticker": "XOM"}])]


def universe_row(cycle: str, ticker: str, **extra) -> dict:
    return {"cycle": cycle, "ticker": ticker, "region": "us", "name": ticker} | extra


def test_replace_screener_universe_upserts_and_drops_missing_listings(screener_cycle):
    db.replace_screener_universe(screener_cycle, [universe_row(screener_cycle, "XOM"),
                                                  universe_row(screener_cycle, "CVX")])
    db.replace_screener_universe(screener_cycle, [universe_row(screener_cycle, "XOM", name="Exxon"),
                                                  universe_row(screener_cycle, "BP.L")])
    rows = {r["ticker"]: r for r in db.get_screener_universe(screener_cycle)}
    assert set(rows) == {"XOM", "BP.L"}  # CVX dropped, BP.L added
    assert rows["XOM"]["name"] == "Exxon"  # updated in place


def test_get_screener_universe_returns_only_that_cycle(screener_cycle):
    db.replace_screener_universe(screener_cycle, [universe_row(screener_cycle, "XOM")])
    assert [r["ticker"] for r in db.get_screener_universe(screener_cycle)] == ["XOM"]
    assert db.get_screener_universe("no-such-cycle") == []
