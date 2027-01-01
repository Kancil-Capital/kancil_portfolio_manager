"""
Financials service: yfinance frames -> template rows (thousands, oldest year first),
with every gap or assumption listed in `notes` and nothing guessed.

yfinance itself is faked; frames are built by hand in yfinance's shape (line labels as the
index, period-end dates as columns, newest first).
"""

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from core.row_map import ROW_MAP, YEARS
from services import financials_service as fs
from services.financials_service import FinancialsUnavailable, RawFinancials

NOW = datetime(2026, 12, 19, tzinfo=timezone.utc)
DATES = [pd.Timestamp(d) for d in ("2025-12-31", "2024-12-31", "2023-12-31")]  # newest first

INFO = {
    "longName": "Example Corp",
    "sector": "Technology",
    "industry": "Software - Infrastructure",
    "currentPrice": 120.0,
    "sharesOutstanding": 1_000_000,
    "currency": "USD",
    "financialCurrency": "USD",
    "lastFiscalYearEnd": int(datetime(2025, 12, 31, tzinfo=timezone.utc).timestamp()),
}

# Values per year, newest first (whole units, as yfinance returns them)
INCOME = {
    "Operating Revenue": [3_000_000, 2_000_000, 1_000_000],
    "Total Revenue": [3_000_000, 2_000_000, 1_000_000],
    "Cost Of Revenue": [1_200_000, 800_000, 400_000],
    "Selling General And Administration": [300_000, 200_000, 100_000],
    "Research And Development": [150_000, 100_000, 50_000],
    "Interest Expense": [30_000, 20_000, 10_000],
    "Other Non Operating Income Expenses": [-5_000, 4_000, 0],
    "Tax Provision": [90_000, 60_000, 30_000],
    "Diluted EPS": [2.5, 1.75, 1.0],
}
CASHFLOW = {
    "Depreciation And Amortization": [60_000, 50_000, 40_000],
    "Change In Receivables": [-10_000, -8_000, -6_000],
    "Change In Inventory": [-7_000, -5_000, -3_000],
    "Change In Payable": [4_000, 3_000, 2_000],
    "Change In Other Working Capital": [1_000, -1_000, 500],
    "Purchase Of PPE": [-80_000, -70_000, -60_000],
}
BALANCE = {
    "Cash And Cash Equivalents": [500_000, 400_000, 300_000],
    "Total Debt": [250_000, 260_000, 270_000],
}


def frame(lines: dict, dates=DATES) -> pd.DataFrame:
    return pd.DataFrame(
        {d: [vals[i] for vals in lines.values()] for i, d in enumerate(dates)},
        index=list(lines),
        dtype=float,
    )


def raw(income=None, balance=None, cashflow=None, info=None) -> RawFinancials:
    return RawFinancials(
        frame(INCOME) if income is None else income,
        frame(BALANCE) if balance is None else balance,
        frame(CASHFLOW) if cashflow is None else cashflow,
        dict(INFO) if info is None else info,
    )


def build(**kw):
    return fs.build_financials("EXM", raw(**kw), fetched_at=NOW)


def notes_for(fin, field, kind=None):
    return [n for n in fin.notes if n.field == field and (kind is None or n.kind == kind)]


def without(lines: dict, *labels) -> dict:
    return {k: v for k, v in lines.items() if k not in labels}


# ── Full build ────────────────────────────────────────────────────────────────

def test_clean_company_fills_every_row_in_thousands_oldest_first():
    fin = build()
    assert [y.label for y in fin.years] == ["FY2023 (Dec)", "FY2024 (Dec)", "FY2025 (Dec)"]
    assert [y.period_end.isoformat() for y in fin.years] == [
        "2023-12-31", "2024-12-31", "2025-12-31"]
    assert set(fin.rows) == {s.key for s in ROW_MAP}
    assert all(len(v) == YEARS and None not in v for v in fin.rows.values())
    assert fin.rows["revenue"] == [1_000.0, 2_000.0, 3_000.0]
    assert fin.rows["cash"] == [300.0, 400.0, 500.0]
    assert fin.model_fit is None
    assert fin.fetched_at == NOW
    # Only the SG&A definition note, nothing missing or assumed
    assert [(n.field, n.kind) for n in fin.notes] == [("sga", "definition")]


def test_signs_follow_the_template():
    fin = build()
    assert fin.rows["interest_expense"] == [-10.0, -20.0, -30.0]   # negative
    assert fin.rows["capex"] == [-60.0, -70.0, -80.0]              # negative
    assert fin.rows["depreciation_amortization"] == [40.0, 50.0, 60.0]  # positive
    assert fin.rows["other_non_operating"] == [0.0, 4.0, -5.0]     # as reported
    assert fin.rows["change_receivables"] == [-6.0, -8.0, -10.0]   # as reported


def test_per_share_rows_are_not_scaled():
    assert build().rows["diluted_eps"] == [1.0, 1.75, 2.5]


def test_no_income_statement_is_unavailable():
    with pytest.raises(FinancialsUnavailable):
        build(income=pd.DataFrame())


def test_no_usable_years_is_unavailable():
    sparse = frame({"Total Revenue": [1.0, 2.0, 3.0]})  # fewer lines than the minimum
    with pytest.raises(FinancialsUnavailable):
        build(income=sparse)


def test_short_history_is_noted():
    two = DATES[:2]
    fin = build(
        income=frame({k: v[:2] for k, v in INCOME.items()}, two),
        balance=frame({k: v[:2] for k, v in BALANCE.items()}, two),
        cashflow=frame({k: v[:2] for k, v in CASHFLOW.items()}, two),
    )
    assert [y.label for y in fin.years] == ["FY2024 (Dec)", "FY2025 (Dec)"]
    assert fin.rows["revenue"] == [2_000.0, 3_000.0]
    assert notes_for(fin, "years", "missing")[0].detail == "only 2 of 3 fiscal years"


# ── Missing data, fallbacks and assumptions ───────────────────────────────────

def test_fallback_label_is_used_and_noted():
    fin = build(income=frame(without(INCOME, "Operating Revenue")))
    assert fin.rows["revenue"] == [1_000.0, 2_000.0, 3_000.0]
    notes = notes_for(fin, "revenue", "fallback")
    assert len(notes) == YEARS
    assert notes[0].detail == "from Total Revenue"


def test_total_debt_falls_back_to_summed_then_long_term_only():
    summed = frame({
        "Cash And Cash Equivalents": BALANCE["Cash And Cash Equivalents"],
        "Long Term Debt And Capital Lease Obligation": [200_000, 200_000, 200_000],
        "Current Debt And Capital Lease Obligation": [50_000, 60_000, 70_000],
    })
    assert build(balance=summed).rows["total_debt"] == [270.0, 260.0, 250.0]

    long_only = frame({
        "Cash And Cash Equivalents": BALANCE["Cash And Cash Equivalents"],
        "Long Term Debt And Capital Lease Obligation": [200_000, 200_000, 200_000],
    })
    fin = build(balance=long_only)
    assert fin.rows["total_debt"] == [200.0, 200.0, 200.0]
    assert notes_for(fin, "total_debt", "fallback")[0].detail == (
        "from Long Term Debt And Capital Lease Obligation")


def test_missing_line_is_blank_and_noted():
    fin = build(balance=frame(without(BALANCE, "Cash And Cash Equivalents")))
    assert fin.rows["cash"] == [None, None, None]
    assert len(notes_for(fin, "cash", "missing")) == YEARS


def test_nan_value_counts_as_missing():
    income = dict(INCOME, **{"Tax Provision": [90_000, np.nan, 30_000]})
    fin = build(income=frame(income))
    # The fallback label isn't there either, so that year is blank and noted
    assert fin.rows["income_tax"] == [30.0, None, 90.0]
    assert [n.period for n in notes_for(fin, "income_tax", "missing")] == ["FY2024 (Dec)"]


def test_absent_zero_if_missing_line_is_assumed_zero():
    fin = build(income=frame(without(INCOME, "Research And Development")))
    assert fin.rows["rd"] == [0.0, 0.0, 0.0]
    assert len(notes_for(fin, "rd", "assumed_zero")) == YEARS


def test_missing_statement_is_never_assumed_zero():
    fin = build(cashflow=pd.DataFrame())
    assert fin.rows["change_inventory"] == [None, None, None]
    notes = notes_for(fin, "change_inventory")
    assert {n.kind for n in notes} == {"missing"}
    assert notes[0].detail == "no cashflow statement for this year"


def test_unmatched_year_column_is_missing_not_zero():
    # Cash flow lacks the oldest year
    cashflow = frame({k: v[:2] for k, v in CASHFLOW.items()}, DATES[:2])
    fin = build(cashflow=cashflow)
    assert fin.rows["change_inventory"] == [None, -5.0, -7.0]
    assert notes_for(fin, "change_inventory", "missing")[0].period == "FY2023 (Dec)"


def test_period_ends_a_few_days_apart_still_match():
    shifted = [d + timedelta(days=3) for d in DATES]
    fin = build(balance=frame(BALANCE, shifted))
    assert fin.rows["cash"] == [300.0, 400.0, 500.0]


def test_period_ends_far_apart_do_not_match():
    shifted = [d + timedelta(days=60) for d in DATES]
    fin = build(balance=frame(BALANCE, shifted))
    assert fin.rows["cash"] == [None, None, None]


def test_sparse_extra_column_is_ignored():
    dates = DATES + [pd.Timestamp("2022-12-31")]
    income = {k: v + [np.nan] for k, v in INCOME.items()}
    income["Total Revenue"][-1] = 500_000  # one line only, below the minimum
    fin = build(income=frame(income, dates))
    assert [y.label for y in fin.years] == ["FY2023 (Dec)", "FY2024 (Dec)", "FY2025 (Dec)"]


def test_definition_note_only_when_the_row_has_data():
    fin = build(income=frame(without(INCOME, "Selling General And Administration")))
    assert notes_for(fin, "sga", "definition") == []


# ── Banks, insurers, REITs ────────────────────────────────────────────────────

BANK = dict(INFO, sector="Financial Services", industry="Banks - Diversified")


def test_bank_rows_that_do_not_exist_are_not_applicable_not_zero():
    income = without(INCOME, "Cost Of Revenue", "Research And Development")
    cashflow = without(CASHFLOW, "Change In Inventory")
    fin = build(income=frame(income), cashflow=frame(cashflow), info=BANK)
    assert fin.model_fit == "bank"
    for key in ("cost_of_revenue", "rd", "change_inventory"):
        assert fin.rows[key] == [None, None, None]
        assert {n.kind for n in notes_for(fin, key)} == {"not_applicable"}


def test_non_financial_missing_rows_stay_missing():
    fin = build(income=frame(without(INCOME, "Cost Of Revenue")))
    assert {n.kind for n in notes_for(fin, "cost_of_revenue")} == {"missing"}


@pytest.mark.parametrize("sector, industry, fit", [
    ("Financial Services", "Banks - Diversified", "bank"),
    ("Financial Services", "Banks - Regional", "bank"),
    ("Financial Services", "Insurance - Life", "insurer"),
    ("Financial Services", "Insurance - Property & Casualty", "insurer"),
    ("Real Estate", "REIT - Office", "reit"),
    ("Financial Services", "Insurance Brokers", None),
    ("Financial Services", "Capital Markets", None),
    ("Real Estate", "Real Estate Services", None),
    ("Technology", "Banks - Diversified", None),  # sector must agree
    ("Technology", "Software - Infrastructure", None),
    (None, None, None),
])
def test_detect_model_fit(sector, industry, fit):
    assert fs.detect_model_fit(sector, industry) == fit


# ── Company info ──────────────────────────────────────────────────────────────

def test_company_info():
    c = build().company
    assert (c.ticker, c.name, c.sector, c.price, c.shares_outstanding) == (
        "EXM", "Example Corp", "Technology", 120.0, 1_000_000.0)
    assert c.last_fiscal_year_end.isoformat() == "2025-12-31"


def test_price_in_pence_is_converted_to_pounds():
    info = dict(INFO, currentPrice=650.0, currency="GBp", financialCurrency="GBP")
    fin = build(info=info)
    assert fin.company.price == 6.5
    assert fin.company.price_currency == "GBP"
    assert notes_for(fin, "price", "price_unit")
    assert not notes_for(fin, "currency")


def test_price_falls_back_to_previous_close():
    info = without(INFO, "currentPrice") | {"previousClose": 99.0}
    assert build(info=info).company.price == 99.0


def test_currency_mismatch_is_noted():
    fin = build(info=dict(INFO, currency="USD", financialCurrency="TWD"))
    assert notes_for(fin, "currency", "currency")[0].detail == "price in USD, statements in TWD"


def test_missing_company_info_is_noted():
    fin = build(info={})
    c = fin.company
    assert (c.name, c.price, c.shares_outstanding, c.sector) == ("EXM", None, None, None)
    assert notes_for(fin, "price", "missing")
    assert notes_for(fin, "shares_outstanding", "missing")
    assert notes_for(fin, "model_fit", "missing")


# ── Helpers ───────────────────────────────────────────────────────────────────

def test_lookup_sums_labels_and_needs_all_of_them():
    df = frame({"A": [1, 2, 3], "B": [10, 20, np.nan]})
    col = DATES[0]
    assert fs._lookup(df, col, ("A",)) == 1.0
    assert fs._lookup(df, col, ("A", "B")) == 11.0
    assert fs._lookup(df, col, ("A", "C")) is None
    assert fs._lookup(df, DATES[2], ("A", "B")) is None


def test_lookup_takes_the_first_of_a_duplicate_label():
    df = pd.DataFrame({DATES[0]: [1.0, 2.0]}, index=["A", "A"])
    assert fs._lookup(df, DATES[0], ("A",)) == 1.0


@pytest.mark.parametrize("value, sign, out", [
    (5.0, "positive", 5.0), (-5.0, "positive", 5.0),
    (5.0, "negative", -5.0), (-5.0, "negative", -5.0),
    (-5.0, "as_reported", -5.0), (5.0, "as_reported", 5.0),
])
def test_apply_sign(value, sign, out):
    assert fs._apply_sign(value, sign) == out


def test_raw_financials_round_trip():
    r = raw()
    back = RawFinancials.from_dict(r.to_dict())
    pd.testing.assert_frame_equal(back.income, r.income, check_freq=False)
    pd.testing.assert_frame_equal(back.cashflow, r.cashflow, check_freq=False)
    assert back.info == r.info


# ── Fetch and cache ───────────────────────────────────────────────────────────

def test_fetch_failure_is_unavailable(monkeypatch):
    def boom(ticker):
        raise RuntimeError("rate limited")
    monkeypatch.setattr(fs.yf, "Ticker", boom)
    with pytest.raises(FinancialsUnavailable, match="rate limited"):
        fs.fetch_raw("EXM")


@pytest.fixture
def fake_fetch(monkeypatch):
    """Count fetches and control the clock and the info yfinance returns."""
    fs.clear_cache()
    state = {"calls": 0, "info": dict(INFO), "now": NOW}

    def fetch(ticker):
        state["calls"] += 1
        return raw(info=dict(state["info"]))

    monkeypatch.setattr(fs, "fetch_raw", fetch)
    monkeypatch.setattr(fs, "_utcnow", lambda: state["now"])
    yield state
    fs.clear_cache()


def test_result_is_cached_for_twelve_hours(fake_fetch):
    first = fs.get_financials("exm ")
    assert fs.get_financials("EXM") is first
    assert fake_fetch["calls"] == 1
    assert first.company.ticker == "EXM"

    fake_fetch["now"] = NOW + timedelta(hours=12, minutes=1)
    fs.get_financials("EXM")
    assert fake_fetch["calls"] == 2


@pytest.mark.parametrize("drop", ["currentPrice", "sharesOutstanding", "sector"])
def test_incomplete_result_is_not_cached(fake_fetch, drop):
    fake_fetch["info"].pop(drop)
    fs.get_financials("EXM")
    fs.get_financials("EXM")
    assert fake_fetch["calls"] == 2


def test_failure_is_not_cached(fake_fetch, monkeypatch):
    def fail(ticker):
        fake_fetch["calls"] += 1
        raise FinancialsUnavailable("down")
    monkeypatch.setattr(fs, "fetch_raw", fail)
    for _ in range(2):
        with pytest.raises(FinancialsUnavailable):
            fs.get_financials("EXM")
    assert fake_fetch["calls"] == 2
