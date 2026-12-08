"""
Screener prices: 24h DB cache, one batched download for stale tickers, stale cache
as a fallback, and USD conversion including pence. yf.download and the DB are faked.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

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


@pytest.fixture
def cache(monkeypatch):
    rows = {}
    monkeypatch.setattr(prices.db, "get_price_cache",
                        lambda tickers: [rows[t] for t in tickers if t in rows])
    monkeypatch.setattr(prices.db, "upsert_price_cache",
                        lambda new: rows.update({r["ticker"]: r for r in new}))
    return rows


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
    cache["XOM"] = {"ticker": "XOM", "series": SERIES, "fetched_at": NOW.isoformat()}
    out = prices.get_series_many(["XOM"], download=lambda *a, **k: pytest.fail("downloaded"))
    assert out == {"XOM": SERIES}


def test_stale_and_missing_fetched_in_one_batch_and_cached(cache):
    cache["XOM"] = {"ticker": "XOM", "series": SERIES, "fetched_at": OLD}
    calls = []

    def download(tickers, **kw):
        calls.append(tickers)
        return download_frame({"XOM": [160.0, 162.0], "BP.L": [560.0, np.nan]})
    out = prices.get_series_many(["XOM", "BP.L"], download)
    assert calls == [["XOM", "BP.L"]]
    assert out["XOM"][-1]["close"] == 162.0 and out["BP.L"][-1]["close"] == 560.0
    assert cache["BP.L"]["fetched_at"] > OLD


def test_failed_download_falls_back_to_stale_cache(cache):
    cache["XOM"] = {"ticker": "XOM", "series": SERIES, "fetched_at": OLD}

    def download(*a, **k):
        raise RuntimeError("rate limited")
    assert prices.get_series_many(["XOM", "NEW"], download) == {"XOM": SERIES}


def test_fx_rates_uses_latest_close_and_skips_usd(cache):
    calls = []

    def download(tickers, **kw):
        calls.append(tickers)
        return download_frame({"GBPUSD=X": [1.30, 1.32]})
    rates = prices.fx_rates({"GBp", "USD", None}, download)
    assert calls == [["GBPUSD=X"]]
    assert rates == {"USD": 1.0, "GBP": 1.32}


@pytest.mark.parametrize("amount, currency, expected", [
    (568.3, "GBp", 568.3 / 100 * 1.32),  # LSE price in pence
    (8.7e10, "GBP", 8.7e10 * 1.32),       # market cap in pounds
    (10.0, "USD", 10.0),                   # USD reporter
    (10.0, "EUR", None),                   # no rate: unknown, not guessed
    (None, "USD", None),
])
def test_to_usd(amount, currency, expected):
    assert prices.to_usd(amount, currency, {"USD": 1.0, "GBP": 1.32}) == pytest.approx(expected)


def test_price_cache_db_helpers(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(db, "get_client", lambda: client)
    db.upsert_price_cache([{"ticker": "XOM"}])
    client.table.return_value.upsert.assert_called_once_with([{"ticker": "XOM"}],
                                                             on_conflict="ticker")
    client.table.return_value.select.return_value.in_.return_value.execute.return_value.data = []
    assert db.get_price_cache(["XOM"]) == []
