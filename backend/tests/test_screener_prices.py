"""
Screener prices: 24h DB cache, one batched download for stale tickers, stale cache
as a fallback, cached misses, and USD conversion including pence. yf.download is
faked; price_cache is the real local table, with test-only tickers.
"""

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

import db.supabase as db
from screener import prices

NOW = datetime.now(timezone.utc)
OLD = (NOW - timedelta(days=2)).isoformat()
SERIES = [{"date": "2026-12-04", "close": 1.0, "volume": 0.0}]


def download_frame(closes: dict[str, list[float]]) -> pd.DataFrame:
    idx = pd.to_datetime(["2026-12-03", "2026-12-04"])
    cols = {(t, f): (c if f == "Close" else [100.0, np.nan]) for t, c in closes.items()
            for f in ("Close", "Volume")}
    return pd.DataFrame(cols, index=idx)


TEST_TICKERS = ["ZZ-A", "ZZ-B", "ZZ-NEW", "ZARUSD=X"]


@pytest.fixture
def cache():
    """put(ticker, fetched_at, series) writes a row to the real price_cache;
    the test tickers are deleted afterwards."""
    def put(ticker, fetched_at, series=SERIES):
        db.upsert_price_cache([{"ticker": ticker, "series": series, "fetched_at": fetched_at}])
    yield put
    db.get_client().table("price_cache").delete().in_("ticker", TEST_TICKERS).execute()


def stored(ticker):
    rows = db.get_price_cache([ticker])
    return rows[0] if rows else None


def fetched_at(ticker):
    return datetime.fromisoformat(stored(ticker)["fetched_at"])


@pytest.mark.parametrize("currency, expected", [
    ("GBp", ("GBP", 100)), ("GBX", ("GBP", 100)), ("USD", ("USD", 1)), ("eur", ("EUR", 1)),
])
def test_major_currency(currency, expected):
    assert prices.major_currency(currency) == expected


def test_series_from_df_drops_days_without_a_close():
    df = pd.DataFrame({"Close": [5.0, np.nan], "Volume": [np.nan, 1.0]},
                      index=pd.to_datetime(["2026-12-04", "2026-12-05"]))
    assert prices.series_from_df(df) == [{"date": "2026-12-04", "close": 5.0, "volume": 0.0}]
    assert prices.series_from_df(None) == []


def test_fresh_cache_makes_no_download(cache):
    cache("ZZ-A", NOW.isoformat())
    out = prices.get_series_many(["ZZ-A"], download=lambda *a, **k: pytest.fail("downloaded"))
    assert out == {"ZZ-A": SERIES}


def test_stale_and_missing_fetched_in_one_batch_and_cached(cache):
    cache("ZZ-A", OLD)
    calls = []

    def download(tickers, **kw):
        calls.append(tickers)
        return download_frame({"ZZ-A": [160.0, 162.0], "ZZ-B": [560.0, np.nan]})
    out = prices.get_series_many(["ZZ-A", "ZZ-B"], download)
    assert calls == [["ZZ-A", "ZZ-B"]]
    assert out["ZZ-A"][-1]["close"] == 162.0 and out["ZZ-B"][-1]["close"] == 560.0
    assert fetched_at("ZZ-A") > NOW - timedelta(minutes=1)
    assert stored("ZZ-B")["series"] == out["ZZ-B"]


def test_failed_download_falls_back_to_stale_cache_and_caches_nothing(cache):
    cache("ZZ-A", OLD)

    def download(*a, **k):
        raise RuntimeError("rate limited")
    assert prices.get_series_many(["ZZ-A", "ZZ-NEW"], download) == {"ZZ-A": SERIES}
    assert stored("ZZ-NEW") is None  # an error is retried next time


def test_a_ticker_yahoo_has_no_prices_for_is_cached_as_a_miss(cache):
    calls = []

    def download(tickers, **kw):
        calls.append(tickers)
        return download_frame({"ZZ-A": [1.0, 2.0]})  # nothing for ZZ-NEW
    assert set(prices.get_series_many(["ZZ-A", "ZZ-NEW"], download)) == {"ZZ-A"}
    assert stored("ZZ-NEW")["series"] == []
    again = prices.get_series_many(["ZZ-A", "ZZ-NEW"], lambda *a, **k: pytest.fail("downloaded"))
    assert set(again) == {"ZZ-A"} and calls == [["ZZ-A", "ZZ-NEW"]]


def test_an_empty_download_never_overwrites_good_cached_prices(cache):
    # yf.download returns all-NaN columns, not an error, for a rate-limited ticker
    cache("ZZ-A", OLD)
    blank = download_frame({"ZZ-A": [np.nan, np.nan]})
    assert prices.get_series_many(["ZZ-A"], lambda *a, **k: blank) == {"ZZ-A": SERIES}
    assert stored("ZZ-A")["series"] == SERIES
    assert fetched_at("ZZ-A") == datetime.fromisoformat(OLD)  # still stale: retried next time

    good = download_frame({"ZZ-A": [1.0, 2.0]})
    assert prices.get_series_many(["ZZ-A"], lambda *a, **k: good)["ZZ-A"][-1]["close"] == 2.0


def test_fx_rates_uses_latest_close_and_skips_usd(cache):
    calls = []

    def download(tickers, **kw):
        calls.append(tickers)
        return download_frame({"ZARUSD=X": [0.050, 0.055]})
    rates = prices.fx_rates({"ZAc", "USD", None}, download)
    assert calls == [["ZARUSD=X"]]
    assert rates == {"USD": 1.0, "ZAR": 0.055}


@pytest.mark.parametrize("amount, currency, expected", [
    (568.3, "GBp", 568.3 / 100 * 1.32),  # LSE price in pence
    (8.7e10, "GBP", 8.7e10 * 1.32),       # market cap in pounds
    (10.0, "USD", 10.0),                   # USD reporter
    (10.0, "EUR", None),                   # no rate: unknown, not guessed
    (None, "USD", None),
])
def test_to_usd(amount, currency, expected):
    assert prices.to_usd(amount, currency, {"USD": 1.0, "GBP": 1.32}) == pytest.approx(expected)


def test_price_cache_db_helpers_round_trip(cache):
    db.upsert_price_cache([{"ticker": "ZZ-A", "series": SERIES, "fetched_at": OLD}])
    db.upsert_price_cache([{"ticker": "ZZ-A", "series": [], "fetched_at": NOW.isoformat()}])
    assert [r["series"] for r in db.get_price_cache(["ZZ-A", "ZZ-B"])] == [[]]  # upserted
