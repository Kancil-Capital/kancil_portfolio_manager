"""
Tests for services/workbook_service.py: the filled template's DCF formulas.
No recalculation engine is available in CI, so these check the formulas themselves.
"""

from datetime import date, datetime, timezone
from io import BytesIO

from openpyxl import load_workbook

from core.row_map import ROW_MAP
from db.financials_models import CompanyInfo, Financials, FiscalYear
from services.workbook_service import build_workbook

PROJECTED = [chr(c) for c in range(ord("K"), ord("S") + 1)]


def dcf_sheet():
    years = [FiscalYear(label=f"FY{y}", period_end=date(y, 12, 31)) for y in (2023, 2024, 2025)]
    fin = Financials(
        company=CompanyInfo(ticker="TEST", name="Test Co", sector=None, industry=None,
                            price=100.0, shares_outstanding=1e9, price_currency="USD",
                            reporting_currency="USD", last_fiscal_year_end=date(2025, 12, 31)),
        years=years,
        rows={s.key: [1000.0, 1100.0, 1200.0] for s in ROW_MAP},
        notes=[],
        fetched_at=datetime.now(timezone.utc),
    )
    return load_workbook(BytesIO(build_workbook(fin)))["DCF"]


def test_fcf_starts_from_ebit_not_ebt():
    d = dcf_sheet()
    assert d["H89"].value == "=G62"
    assert d["S89"].value == "=R62"


def test_terminal_ebitda_adds_back_d_and_a():
    d = dcf_sheet()
    assert d["H124"].value == "=H89+H101"
    assert d["S124"].value == "=S89+S101"
    assert d["L14"].value == "=S124*Terminal_Multiple"


def test_capex_reaches_free_cash_flow():
    d = dcf_sheet()
    assert [d[f"{c}113"].value for c in "HIJ"] == [
        "='Cash Flow'!B36/1000", "='Cash Flow'!C36/1000", "='Cash Flow'!D36/1000"]
    for c in PROJECTED:
        prev = chr(ord(c) - 1)
        assert d[f"{c}113"].value == f"=-{c}114*{c}86"
        assert d[f"{c}114"].value == f"={prev}114"
    assert d["S115"].value == "=S98+S101+S109+S113"


def test_net_income_subtracts_tax_in_every_column():
    d = dcf_sheet()
    for c in "GHIJKLMNOPQRS":
        assert d[f"{c}79"].value.replace("IFERROR(", "").startswith(f"={c}72-{c}75")


def test_implied_terminal_growth_and_first_wc_change():
    d = dcf_sheet()
    assert d["L15"].value == "=(L14*Final_Discount_Rate-S115)/(S115+L14)"
    assert d["H110"].value == "N/A"
