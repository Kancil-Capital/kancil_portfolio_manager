"""
Company names resolve to tickers through pytickersymbols, not only the short manual list.
Without the package, get_ticker_lookup falls back silently and most companies get no sentiment.
"""

import pytest

import core.sentiment as sentiment


@pytest.fixture
def lookup(monkeypatch):
    """A lookup built from scratch, so a cached one can't hide a missing package."""
    monkeypatch.setattr(sentiment, "_ticker_lookup", None)
    monkeypatch.setattr(sentiment, "_ticker_lookup_lower", None)
    monkeypatch.setattr(sentiment, "_known_tickers_set", None)
    return sentiment.get_ticker_lookup()


def test_lookup_covers_the_major_us_indices(lookup):
    _, _, known_tickers = lookup
    assert len(known_tickers) > 400


@pytest.mark.parametrize("name, ticker", [("crowdstrike", "CRWD"), ("broadcom", "AVGO")])
def test_companies_outside_the_manual_list_are_known(lookup, name, ticker):
    _, by_lower_name, known_tickers = lookup
    assert by_lower_name[name] == ticker
    assert ticker in known_tickers


def test_manual_names_still_win(lookup):
    _, by_lower_name, _ = lookup
    assert by_lower_name["google"] == "GOOGL"
    assert by_lower_name["facebook"] == "META"
