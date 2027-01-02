"""
Cycle scrape: statements become {period: {line: value}}, only wanted info fields are
kept, one failing ticker doesn't stop the rest, and already-scraped listings are
skipped. yfinance, the earnings calendar and the DB are faked.
"""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

import db.supabase as db
from screener import scrape
from screener.config_loader import load_config


def frame(rows: dict) -> pd.DataFrame:
    periods = [pd.Timestamp("2025-12-31"), pd.Timestamp("2024-12-31")]
    return pd.DataFrame(rows, index=periods).T


INCOME = frame({"Total Revenue": [100.0, 90.0], "Net Income": [10.0, np.nan],
                "Cost Of Revenue": [50.0, 45.0]})


def fake_ticker(info=None, income=INCOME):
    return lambda symbol: SimpleNamespace(
        info=info if info is not None else {"sharesOutstanding": 5, "longBusinessSummary": "x"},
        income_stmt=income, balance_sheet=frame({"Total Debt": [3.0, 4.0]}),
        cashflow=pd.DataFrame())


def test_statement_to_json_keeps_wanted_lines_and_skips_missing():
    out = scrape.statement_to_json(INCOME, ["Total Revenue", "Net Income", "EBITDA"])
    assert out == {"2025-12-31": {"Total Revenue": 100.0, "Net Income": 10.0},
                   "2024-12-31": {"Total Revenue": 90.0}}
    assert scrape.statement_to_json(None, ["x"]) == {}
    assert scrape.statement_to_json(frame({"Net Income": [np.inf, np.nan]}), ["Net Income"]) == {}


def test_reporting_periods_counts_periods_with_revenue():
    assert scrape.reporting_periods({"income": {"a": {"Total Revenue": 1}, "b": {"EBIT": 1}}}) == 1
    assert scrape.reporting_periods({}) == 0


def test_scrape_listing_builds_snapshot_row(monkeypatch):
    monkeypatch.setattr(scrape.market_service, "get_upcoming_earnings",
                        lambda tickers, days_ahead: [{"earnings_date": "2027-02-01"}])
    row = scrape.scrape_listing("XOM", "2026-C1", fake_ticker())
    assert row["info"] == {"sharesOutstanding": 5}
    assert row["statements"]["balance"]["2024-12-31"] == {"Total Debt": 4.0}
    assert row["statements"]["cashflow"] == {}
    assert row["reporting_periods"] == 2
    assert row["next_earnings_date"] == "2027-02-01"


def test_forward_revenue_growth_reads_next_year_or_none():
    def estimate(growth):
        return SimpleNamespace(revenue_estimate=pd.DataFrame({"growth": [0.1, growth]},
                                                             index=["0y", "+1y"]))
    assert scrape.forward_revenue_growth(estimate(0.2)) == pytest.approx(0.2)
    assert scrape.forward_revenue_growth(estimate(np.nan)) is None
    assert scrape.forward_revenue_growth(SimpleNamespace(revenue_estimate=pd.DataFrame())) is None


def test_scrape_listing_keeps_forward_estimates(monkeypatch):
    monkeypatch.setattr(scrape.market_service, "get_upcoming_earnings", lambda *a, **k: [])
    t = fake_ticker(info={"forwardEps": 3.0})("X")
    t.revenue_estimate = pd.DataFrame({"growth": [0.2]}, index=["+1y"])
    row = scrape.scrape_listing("X", "2026-C1", lambda s: t)
    assert row["info"] == {"forwardEps": 3.0, "forwardRevenueGrowth": 0.2}


def test_scrape_listing_raises_when_yahoo_returns_nothing(monkeypatch):
    monkeypatch.setattr(scrape.market_service, "get_upcoming_earnings", lambda *a, **k: [])
    empty = lambda s: SimpleNamespace(info={}, income_stmt=None,  # noqa: E731
                                      balance_sheet=None, cashflow=None)
    with pytest.raises(ValueError):
        scrape.scrape_listing("ZZZ", "2026-C1", empty)


def test_scrape_tickers_skips_failures(monkeypatch):
    stored = []
    monkeypatch.setattr(scrape, "PAUSE_S", 0)
    monkeypatch.setattr(scrape.db, "upsert_screener_snapshot", stored.append)

    def scrape_listing(ticker, cycle):
        if ticker == "BAD":
            raise RuntimeError("rate limited")
        return {"ticker": ticker}
    monkeypatch.setattr(scrape, "scrape_listing", scrape_listing)
    assert scrape.scrape_tickers(["XOM", "BAD", "CVX"], "2026-C1") == 2
    assert stored == [{"ticker": "XOM"}, {"ticker": "CVX"}]


@pytest.mark.parametrize("only_missing, expected", [(True, ["CVX"]), (False, ["XOM", "CVX"])])
def test_run_cycle_scrape_skips_already_scraped(monkeypatch, only_missing, expected):
    monkeypatch.setattr(scrape.db, "get_screener_universe",
                        lambda c: [{"ticker": "XOM"}, {"ticker": "CVX"}])
    monkeypatch.setattr(scrape.db, "get_screener_snapshots", lambda c: [{"ticker": "XOM"}])
    seen = []
    monkeypatch.setattr(scrape, "scrape_tickers", lambda t, c: seen.append(t) or len(t))
    assert scrape.run_cycle_scrape(load_config(), only_missing) == len(expected)
    assert seen == [expected]


def test_snapshot_db_helpers_round_trip(screener_cycle):
    db.replace_screener_universe(screener_cycle, [{"cycle": screener_cycle, "ticker": "XOM",
                                                   "region": "us"}])
    row = {"cycle": screener_cycle, "ticker": "XOM", "info": {"sharesOutstanding": 5},
           "statements": {"income": {}}, "reporting_periods": 3, "next_earnings_date": "2027-02-01"}
    db.upsert_screener_snapshot(row)
    db.upsert_screener_snapshot(row | {"reporting_periods": 4})  # upsert, not a second row
    [stored] = db.get_screener_snapshots(screener_cycle)
    assert stored["info"] == {"sharesOutstanding": 5} and stored["reporting_periods"] == 4
    assert db.get_screener_snapshots("no-such-cycle") == []
