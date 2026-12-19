"""
db/financials_models.py
Shapes for the statement data behind the Excel export (see services/financials_service.py).

All statement values are in thousands of the reporting currency, oldest fiscal year first,
which is the layout the valuation template expects.
"""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

# What went wrong (or was assumed) for a field. These feed the workbook's "Data notes" box.
#   missing         yfinance had no value; the cell is left blank
#   fallback        filled from a second-choice yfinance label
#   assumed_zero    a line that is normally absent when zero (e.g. R&D); filled with 0
#   not_applicable  the line does not exist for this kind of company (e.g. COGS for a bank)
#   currency        price currency differs from the statements' currency
#   price_unit      price was quoted in a minor unit (pence) and was converted
#   definition      the row uses Yahoo's definition, which can differ from Capital IQ's
NoteKind = Literal[
    "missing", "fallback", "assumed_zero", "not_applicable", "currency", "price_unit",
    "definition",
]

# Company types the free-cash-flow DCF does not fit
ModelFit = Literal["bank", "insurer", "reit"]


class FiscalYear(BaseModel):
    label: str          # "FY2025 (Jun)"
    period_end: date


class DataNote(BaseModel):
    field: str          # row key (e.g. "revenue") or "price" / "currency" / "years"
    period: str | None = None
    kind: NoteKind
    detail: str | None = None


class CompanyInfo(BaseModel):
    ticker: str
    name: str
    sector: str | None
    industry: str | None
    price: float | None                 # major currency unit (GBP, not pence)
    shares_outstanding: float | None
    price_currency: str | None
    reporting_currency: str | None
    last_fiscal_year_end: date | None


class Financials(BaseModel):
    company: CompanyInfo
    years: list[FiscalYear]             # oldest first
    rows: dict[str, list[float | None]] # row key -> one value per year, in thousands
    model_fit: ModelFit | None = None
    notes: list[DataNote]
    fetched_at: datetime
