"""
Screener pathway metrics: computed from statements, price and FX (not Yahoo's ratio
fields), USD conversion applied where a statement meets the market cap, and None
(UNKNOWN) instead of a misleading number when an input is missing or negative.
"""

from datetime import date

import pytest

from screener import metrics
from screener.config_loader import load_config
from screener.metrics import CompanyData

YEARS = ["2025-12-31", "2024-12-31", "2023-12-31", "2022-12-31"]
INCOME = [  # newest first
    {"Total Revenue": 200.0, "Gross Profit": 120.0, "Operating Income": 40.0, "EBIT": 40.0,
     "EBITDA": 60.0, "Net Income": 25.0, "Interest Expense": 4.0, "Diluted EPS": 2.5,
     "Tax Rate For Calcs": 0.25},
    {"Total Revenue": 160.0, "Operating Income": 24.0, "Net Income": 20.0, "Diluted EPS": 2.0},
    {"Total Revenue": 140.0},
    {"Total Revenue": 100.0},
]
BALANCE = [{"Stockholders Equity": 100.0, "Total Debt": 50.0, "Cash And Cash Equivalents": 30.0},
           {"Stockholders Equity": 150.0}]
CASHFLOW = [{"Free Cash Flow": 30.0}, {"Free Cash Flow": 20.0}]


def snapshot(income=INCOME, balance=BALANCE, cashflow=CASHFLOW):
    def by_year(rows):
        return dict(zip(YEARS, rows))
    return {"info": {"sharesOutstanding": 10.0, "forwardEps": 3.0,
                     "forwardRevenueGrowth": 0.12}, "reporting_periods": len(income),
            "statements": {"income": by_year(income), "balance": by_year(balance),
                           "cashflow": by_year(cashflow)}}


def data(snap=None, currency="USD", financial="USD", price=30.0, rates=None):
    row = {"ticker": "T", "currency": currency, "financial_currency": financial, "price": price}
    return CompanyData(row=row, snapshot=snap or snapshot(), prices=[],
                       rates=rates or {"USD": 1.0, "GBP": 1.25}, today=date(2026, 12, 6))


def m(key, d=None):
    return metrics.compute(key, d or data())


def test_quality_metrics():
    assert m("roic") == pytest.approx(40 * 0.75 / (50 + 100 - 30))
    assert m("roe") == pytest.approx(25 / 125)  # average of the last two year ends
    assert m("debt_to_equity") == pytest.approx(0.5)
    assert m("interest_cover") == pytest.approx(10)
    assert m("net_debt_to_ebitda") == pytest.approx((50 - 30) / 60)


def test_value_metrics_use_our_market_cap():
    cap = 10 * 30.0
    assert m("ev_ebitda") == pytest.approx((cap + 50 - 30) / 60)
    assert m("fcf_yield") == pytest.approx(30 / cap)
    assert m("pb") == pytest.approx(cap / 100)
    assert m("pe") == pytest.approx(cap / 25)
    assert m("ev_revenue") == pytest.approx((cap + 50 - 30) / 200)
    assert m("forward_pe") == pytest.approx(30 / 3)


def test_usd_reporter_trading_in_pence():
    # Price 2400p = £24 = $30; statements already USD, so the ratios match the USD case
    d = data(currency="GBp", financial="USD", price=2400.0)
    assert m("pe", d) == pytest.approx(m("pe"))
    assert m("fcf_yield", d) == pytest.approx(m("fcf_yield"))


def test_gbp_reporter_converts_statements():
    d = data(currency="GBp", financial="GBP", price=2400.0)  # $30 a share, statements in £
    assert m("pe", d) == pytest.approx(300 / (25 * 1.25))


def test_forward_pe_of_a_pence_line_uses_eps_in_pounds():
    d = data(currency="GBp", financial="USD", price=2400.0)  # £24 a share, EPS £3
    assert m("forward_pe", d) == pytest.approx(8)


def test_net_cash_is_negative_net_debt():
    d = data(snapshot(balance=[{"Total Debt": 10.0, "Cash And Cash Equivalents": 70.0}]))
    assert m("net_debt_to_ebitda", d) == pytest.approx(-1)


@pytest.mark.parametrize("info", [{}, {"forwardEps": -1.0}])
def test_forward_metrics_without_usable_estimates_are_unknown(info):
    d = data(snapshot() | {"info": {"sharesOutstanding": 10.0, **info}})
    assert m("forward_pe", d) is None and m("forward_revenue_growth", d) is None


def test_growth_and_turnaround_metrics():
    assert m("revenue_cagr_3y") == pytest.approx(2 ** (1 / 3) - 1)
    assert m("eps_growth") == pytest.approx(0.25)
    assert m("operating_margin") == pytest.approx(0.20)
    assert m("operating_margin_change") == pytest.approx(0.20 - 0.15)
    assert m("fcf_growth") == pytest.approx(0.5)
    assert m("forward_revenue_growth") == pytest.approx(0.12)
    assert m("gross_margin") == pytest.approx(0.6)
    assert m("rule_of_40") == pytest.approx(25 + 15)  # 160 -> 200, FCF 30 of 200


def test_eps_growth_falls_back_to_net_income():
    income = [{k: v for k, v in row.items() if k != "Diluted EPS"} for row in INCOME]
    assert m("eps_growth", data(snapshot(income=income))) == pytest.approx(0.25)


@pytest.mark.parametrize("key, snap", [
    ("roic", snapshot(income=[{**INCOME[0], "Tax Rate For Calcs": None}] + INCOME[1:])),
    ("revenue_cagr_3y", snapshot(income=INCOME[:3])),  # three reports: no 3-year CAGR
    ("roe", snapshot(balance=[{"Stockholders Equity": -5.0}])),
    ("roe", snapshot(balance=[{"Stockholders Equity": 150.0}, {"Stockholders Equity": -5.0}])),
    ("debt_to_equity", snapshot(balance=[{"Stockholders Equity": -5.0, "Total Debt": 9.0}])),
    ("interest_cover", snapshot(income=[{**INCOME[0], "Interest Expense": 0.0}])),
    ("pe", snapshot(income=[{**INCOME[0], "Net Income": -1.0}])),
    ("net_debt_to_ebitda", snapshot(income=[{**INCOME[0], "EBITDA": -20.0}])),
    ("net_debt_to_ebitda", snapshot(balance=[{}])),
    ("gross_margin", snapshot(income=[{"Total Revenue": 200.0}])),
    ("rule_of_40", snapshot(income=INCOME[:1])),  # one report: no growth
    ("fcf_growth", snapshot(cashflow=[{"Free Cash Flow": 5.0}, {"Free Cash Flow": 0.0}])),
])
def test_missing_or_meaningless_inputs_are_unknown(key, snap):
    assert m(key, data(snap)) is None


def test_negative_ebitda_gives_negative_ev_ebitda_not_unknown():
    snap = snapshot(income=[{**INCOME[0], "EBITDA": -20.0}])
    assert m("ev_ebitda", data(snap)) < 0  # the 0-5 'between' threshold then fails it


def test_missing_fx_rate_is_unknown():
    d = data(currency="EUR", financial="EUR", rates={"USD": 1.0})
    assert m("fcf_yield", d) is None and m("roe", d) is not None  # same-currency ratio is fine


def test_data_completeness():
    assert m("data_completeness") == 1.0
    sparse = data(snapshot(income=INCOME[:1], balance=[{}], cashflow=[{}]))
    assert 0 < m("data_completeness", sparse) < 0.5
    assert metrics.compute("data_completeness", CompanyData({}, None, [], {})) is None


def test_data_completeness_ignores_display_only_metrics():
    loss = data(snapshot(income=[{**INCOME[0], "Net Income": -25.0}] + INCOME[1:]))
    assert m("pe", loss) is None and m("data_completeness", loss) == 1.0
    filters = load_config().all_filters()
    deciding = {f.metric for f in filters if f.mode != "desc"}
    assert metrics.DISPLAY_ONLY == {f.metric for f in filters} - deciding
