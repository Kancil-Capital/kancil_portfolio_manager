"""
Screener metrics, stage 1-2: market cap and traded value in USD (pence and FX
handled), listing status, years listed and reporting periods. A missing input is
None, never a guess.
"""

from datetime import date

import pytest

from screener import metrics
from screener.metrics import CompanyData

RATES = {"USD": 1.0, "GBP": 1.32}
BP_ROW = {"ticker": "BP.L", "currency": "GBp", "financial_currency": "USD", "price": 568.3,
          "market_cap": 8.7e10, "avg_volume_3m": 3.2e7, "listing_status": "active",
          "first_trade_date": "1988-07-01"}
BP_SNAP = {"info": {"sharesOutstanding": 1.5e10}, "reporting_periods": 3, "statements": {
    "income": {"2025-12-31": {"Net Income": 1.0}, "2024-12-31": {"Net Income": 2.0}}}}


def data(row=None, snapshot=BP_SNAP, prices=None, rates=RATES):
    return CompanyData(row=row or BP_ROW, snapshot=snapshot, prices=prices or [], rates=rates,
                       today=date(2026, 12, 6))


def test_registry_has_stage_1_and_2_metrics():
    assert {"market_cap_usd", "adv_usd_3m", "listing_active", "years_listed",
            "reporting_periods"} <= set(metrics.REGISTRY)
    assert all(m.definition for m in metrics.REGISTRY.values())


def test_company_data_reads_statements_newest_first():
    d = data()
    assert d.periods("income") == ["2025-12-31", "2024-12-31"]
    assert d.line("income", "Net Income") == 1.0
    assert d.line("income", "Net Income", years_back=1) == 2.0
    assert d.line("income", "Net Income", years_back=2) is None
    assert data(snapshot=None).line("income", "Net Income") is None


def test_price_usd_converts_pence_and_prefers_cached_close():
    assert data().price_usd() == pytest.approx(5.683 * 1.32)
    assert data(prices=[{"close": 600.0, "volume": 1}]).price_usd() == pytest.approx(6 * 1.32)


def test_fin_usd_uses_reporting_currency():
    assert data().fin_usd(100.0) == 100.0  # BP reports in USD though it trades in GBp
    gbp = BP_ROW | {"financial_currency": "GBP"}
    assert data(row=gbp).fin_usd(100.0) == pytest.approx(132.0)


def test_market_cap_from_shares_then_falls_back_to_yahoo_cap():
    assert metrics.compute("market_cap_usd", data()) == pytest.approx(1.5e10 * 5.683 * 1.32)
    no_shares = {**BP_SNAP, "info": {}}
    assert metrics.compute("market_cap_usd", data(snapshot=no_shares)) == \
        pytest.approx(8.7e10 * 1.32)  # market_cap is in pounds, not pence
    assert metrics.compute("market_cap_usd", data(snapshot=None, rates={"USD": 1.0})) is None


def test_adv_uses_last_63_days_of_prices():
    prices = [{"close": 1000.0, "volume": 1e9}] + [{"close": 500.0, "volume": 2e6}] * 63
    assert metrics.compute("adv_usd_3m", data(prices=prices)) == pytest.approx(
        500 * 2e6 / 100 * 1.32)


def test_adv_counts_days_without_trades_as_zero():
    half = [{"close": 500.0, "volume": 2e6}] * 32 + [{"close": 500.0, "volume": 0.0}] * 31
    assert metrics.compute("adv_usd_3m", data(prices=half)) == pytest.approx(
        500 * 2e6 * 32 / 63 / 100 * 1.32)  # 32 trading days out of 63


def test_adv_with_no_volume_at_all_falls_back_to_universe_row():
    flat = [{"close": 500.0, "volume": 0.0}] * 63
    assert metrics.compute("adv_usd_3m", data(prices=flat)) == pytest.approx(3.2e7 * 5.683 * 1.32)


def test_adv_falls_back_to_universe_row_then_none():
    assert metrics.compute("adv_usd_3m", data()) == pytest.approx(3.2e7 * 5.683 * 1.32)
    row = BP_ROW | {"avg_volume_3m": None}
    assert metrics.compute("adv_usd_3m", data(row=row)) is None


@pytest.mark.parametrize("status, expected", [("active", 1.0), ("inactive", 0.0),
                                              ("unknown", None)])
def test_listing_active(status, expected):
    assert metrics.compute("listing_active", data(row=BP_ROW | {"listing_status": status})) \
        == expected


def test_years_listed_and_reporting_periods():
    assert metrics.compute("years_listed", data()) == pytest.approx(38.43, abs=0.01)
    assert metrics.compute("years_listed", data(row=BP_ROW | {"first_trade_date": None})) is None
    assert metrics.compute("reporting_periods", data()) == 3
    assert metrics.compute("reporting_periods", data(snapshot=None)) is None


def test_compute_turns_calculation_errors_into_none(monkeypatch):
    @metrics.metric("_boom", "Boom", "x", "value", "Divides by zero.")
    def boom(d):
        return 1 / 0
    try:
        assert metrics.compute("_boom", data()) is None
        assert metrics.compute_all(data(), {"_boom", "reporting_periods"}) == {
            "_boom": None, "reporting_periods": 3.0}
    finally:
        metrics.REGISTRY.pop("_boom")
