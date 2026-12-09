"""
core/row_map.py
The row map: which yfinance line fills which cell of the valuation template.

If the CIO changes the template, this is the only file that changes. Cells are B:D on each
statement sheet (three fiscal years, oldest on the left, Capital IQ's "Latest on Right").
"""

from dataclasses import dataclass
from typing import Literal

Sign = Literal["positive", "negative", "as_reported"]
Statement = Literal["income", "balance", "cashflow"]

YEARS = 3               # fiscal years the template holds
SCALE = 1_000           # template is in thousands; yfinance returns whole units
COLUMNS = ("B", "C", "D")
HEADER_ROWS = (13, 14, 15)  # fiscal-year label, "Current/Restated", period-end date


@dataclass(frozen=True)
class RowSpec:
    key: str
    statement: Statement
    sheet: str
    row: int
    capiq_label: str
    # Alternatives tried in order. Each alternative is one or more yfinance labels that are
    # summed, and every label must be present for the alternative to count.
    sources: tuple[tuple[str, ...], ...]
    sign: Sign
    # A line yfinance omits when it is zero: fill 0 and note it, instead of leaving it blank
    zero_if_missing: bool = False
    # Line does not exist for banks, insurers and REITs: a gap there is "not applicable"
    na_for_financials: bool = False

    @property
    def cells(self) -> str:
        return f"{COLUMNS[0]}{self.row}:{COLUMNS[-1]}{self.row}"


ROW_MAP: tuple[RowSpec, ...] = (
    RowSpec("revenue", "income", "Income Statement", 21, "Revenue",
            (("Total Revenue",), ("Operating Revenue",)), "positive"),
    RowSpec("cost_of_revenue", "income", "Income Statement", 23, "Cost Of Goods Sold",
            (("Cost Of Revenue",),), "positive", na_for_financials=True),
    RowSpec("sga", "income", "Income Statement", 26, "Selling General & Admin Exp.",
            (("Selling General And Administration",),), "positive", na_for_financials=True),
    RowSpec("rd", "income", "Income Statement", 27, "R & D Exp.",
            (("Research And Development",),), "positive",
            zero_if_missing=True, na_for_financials=True),
    # The DCF adds interest to EBIT, so it must be negative; yfinance reports it positive
    RowSpec("interest_expense", "income", "Income Statement", 31, "Interest Expense",
            (("Interest Expense",), ("Interest Expense Non Operating",)), "negative"),
    RowSpec("other_non_operating", "income", "Income Statement", 35, "Other Non-Operating Inc.",
            (("Other Non Operating Income Expenses",),), "as_reported", zero_if_missing=True),
    RowSpec("income_tax", "income", "Income Statement", 43, "Income Tax Expense",
            (("Tax Provision",), ("Income Tax Expense",)), "as_reported"),
    RowSpec("depreciation_amortization", "cashflow", "Cash Flow", 22, "Depreciation & Amort.",
            (("Depreciation And Amortization",), ("Depreciation Amortization Depletion",)),
            "positive"),
    RowSpec("change_receivables", "cashflow", "Cash Flow", 30, "Change in Acc. Receivable",
            (("Change In Receivables",), ("Changes In Account Receivables",)),
            "as_reported", na_for_financials=True),
    RowSpec("change_inventory", "cashflow", "Cash Flow", 31, "Change In Inventories",
            (("Change In Inventory",),), "as_reported",
            zero_if_missing=True, na_for_financials=True),
    RowSpec("change_payables", "cashflow", "Cash Flow", 32, "Change in Acc. Payable",
            (("Change In Payable",), ("Change In Payables And Accrued Expense",)),
            "as_reported", na_for_financials=True),
    RowSpec("change_other_working_capital", "cashflow", "Cash Flow", 33,
            "Change in Other Net Operating Assets",
            (("Change In Other Working Capital",),
             ("Change In Other Current Assets", "Change In Other Current Liabilities"),
             ("Change In Prepaid Assets",),  # LLY: matches the Capital IQ figure exactly
             ("Change In Other Current Assets",)), "as_reported"),
    RowSpec("cash", "balance", "Balance Sheet", 22, "Cash and Equivalents",
            (("Cash And Cash Equivalents",),
             ("Cash Cash Equivalents And Short Term Investments",)), "positive"),
    RowSpec("total_debt", "balance", "Balance Sheet", 71, "Total Debt",
            (("Total Debt",),
             ("Long Term Debt And Capital Lease Obligation",
              "Current Debt And Capital Lease Obligation")), "positive"),
)

# Prices quoted in a minor currency unit: yfinance code -> (major currency, divisor)
MINOR_UNITS: dict[str, tuple[str, int]] = {
    "GBp": ("GBP", 100),
    "GBX": ("GBP", 100),
    "ZAc": ("ZAR", 100),
    "ILA": ("ILS", 100),
}
