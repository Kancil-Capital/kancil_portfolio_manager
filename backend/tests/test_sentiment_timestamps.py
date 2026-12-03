"""
Regression: get_sentiment_data must parse article timestamps whose ISO formats mix
fractional and whole seconds. With the format inferred from the first row
("...07:03:08.1733+00:00"), a later "...15:35:00+00:00" fails to parse. Prices, the
exchange timezone and the DB are faked, so no network calls are made.
"""

import pandas as pd
import pytest

import services.market_service as market_service
import services.sentiment_service as sentiment_service

# Fractional seconds first, so a format inferred from row one would not fit row two
RAW_TIMESTAMPS = ["2026-10-25T07:03:08.1733+00:00", "2026-11-27T15:35:00+00:00"]
EXPECTED = [
    pd.Timestamp("2026-10-25T07:03:08.1733", tz="UTC"),
    pd.Timestamp("2026-11-27T15:35:00", tz="UTC"),
]


@pytest.fixture
def parsed_timestamps(monkeypatch):
    """Fake prices and tz, and capture the timestamps the service hands to exchange_dates."""
    days = pd.bdate_range("2026-06-01", "2026-11-27")
    prices = pd.DataFrame({c: 100.0 for c in ["open", "high", "low", "close"]} | {"volume": 1_000},
                          index=days)
    monkeypatch.setattr(market_service, "get_raw_price_df", lambda t, period="6mo": prices)
    monkeypatch.setattr(market_service, "get_exchange_timezone", lambda t: "UTC")
    monkeypatch.setattr(sentiment_service.db, "get_tracked_ticker", lambda t: None)

    captured = []
    real_exchange_dates = sentiment_service.exchange_dates

    def spy_exchange_dates(timestamps, tz):
        captured.append(timestamps.copy())
        return real_exchange_dates(timestamps, tz)

    monkeypatch.setattr(sentiment_service, "exchange_dates", spy_exchange_dates)

    def install(column):
        rows = [{"affected": "TEST", "sentiment": 0.5, "confidence": 0.9,
                 column: ts, "title": "Some headline"} for ts in RAW_TIMESTAMPS]
        monkeypatch.setattr(sentiment_service.db, "get_sentiments_rpc", lambda *a: rows)
        return captured
    return install


@pytest.mark.parametrize("column", ["a_timestamp", "timestamp"])
def test_mixed_iso_formats_parse_as_tz_aware_utc(parsed_timestamps, column):
    captured = parsed_timestamps(column)

    data = sentiment_service.get_sentiment_data("TEST")  # must not raise

    assert data is not None
    assert len(captured) == 1
    timestamps = captured[0]
    assert str(timestamps.dt.tz) == "UTC"
    assert timestamps.tolist() == EXPECTED
    assert [d.date for d in data.daily] == ["2026-10-25", "2026-11-27"]
