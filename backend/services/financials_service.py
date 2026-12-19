"""
services/financials_service.py
Annual statements for one stock from yfinance, shaped for the valuation template.

get_financials(ticker) fetches the income statement, balance sheet, cash flow and company
info, keeps the latest three fiscal years (oldest first), maps yfinance lines to template
rows (core/row_map.py) in thousands, and caches the result for 12 hours in memory, the same
pattern as the PEAD signals. Nothing is stored in the database.

Missing figures are left blank and listed in `Financials.notes`; they are never guessed.
"""

import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pandas as pd
import yfinance as yf

from core.row_map import MINOR_UNITS, ROW_MAP, SCALE, YEARS, RowSpec
from db.financials_models import (
    CompanyInfo,
    DataNote,
    Financials,
    FiscalYear,
    ModelFit,
)
from services import market_service

log = logging.getLogger(__name__)

_TTL = timedelta(hours=12)
# yfinance sometimes appends an oldest column with only a handful of lines; ignore those
_MIN_FILLED_LINES = 5
# Statements of one company should share period-end dates; allow a few days of drift
_DATE_TOLERANCE = timedelta(days=10)

_cache: dict[str, tuple[datetime, Financials]] = {}
_cache_lock = threading.Lock()


class FinancialsUnavailable(Exception):
    """yfinance has no usable annual statements for this ticker."""


@dataclass
class RawFinancials:
    income: pd.DataFrame
    balance: pd.DataFrame
    cashflow: pd.DataFrame
    info: dict

    def to_dict(self) -> dict:
        """JSON-serialisable form, used to record test fixtures."""
        def frame(df: pd.DataFrame) -> dict:
            return {
                "index": [str(i) for i in df.index],
                "columns": [pd.Timestamp(c).isoformat() for c in df.columns],
                "data": [[None if pd.isna(v) else float(v) for v in row] for row in df.to_numpy()],
            }
        return {
            "income": frame(self.income),
            "balance": frame(self.balance),
            "cashflow": frame(self.cashflow),
            "info": {k: v for k, v in self.info.items() if isinstance(v, (str, int, float, bool))},
        }

    @classmethod
    def from_dict(cls, d: dict) -> "RawFinancials":
        def frame(f: dict) -> pd.DataFrame:
            return pd.DataFrame(
                f["data"], index=f["index"], columns=pd.to_datetime(f["columns"]),
            ).astype(float)
        return cls(frame(d["income"]), frame(d["balance"]), frame(d["cashflow"]), d["info"])


# ── Fetch ──────────────────────────────────────────────────────────────────────

def fetch_raw(ticker: str) -> RawFinancials:
    """Call yfinance for the three annual statements and the company info."""
    try:
        t = yf.Ticker(ticker)
        income, balance, cashflow = t.income_stmt, t.balance_sheet, t.cashflow
    except Exception as e:
        raise FinancialsUnavailable(f"yfinance request failed for {ticker}: {e}") from e
    info = market_service.get_ticker_info(ticker)
    return RawFinancials(income, balance, cashflow, info)


# ── Normalise ──────────────────────────────────────────────────────────────────

def _usable(df: object) -> bool:
    return isinstance(df, pd.DataFrame) and not df.empty


def _select_years(income: pd.DataFrame) -> list[pd.Timestamp]:
    """Latest fiscal years with real data in the income statement, oldest first."""
    cols = [pd.Timestamp(c) for c in income.columns]
    filled = {c: income.iloc[:, i].notna().sum() for i, c in enumerate(cols)}
    good = sorted((c for c in cols if filled[c] >= _MIN_FILLED_LINES), reverse=True)
    return list(reversed(good[:YEARS]))


def _find_column(df: pd.DataFrame, when: pd.Timestamp):
    """Column of `df` whose period end is closest to `when` (within tolerance), else None."""
    best, best_gap = None, None
    for col in df.columns:
        gap = abs(pd.Timestamp(col) - when)
        if gap <= _DATE_TOLERANCE and (best_gap is None or gap < best_gap):
            best, best_gap = col, gap
    return best


def _year_label(ts: pd.Timestamp) -> str:
    return f"FY{ts.year} ({ts.strftime('%b')})"


def _lookup(df: pd.DataFrame, col, labels: tuple[str, ...]) -> float | None:
    """Sum of `labels` for one column; None unless every label has a value."""
    total = 0.0
    for label in labels:
        if label not in df.index:
            return None
        v = df.at[label, col]
        if isinstance(v, pd.Series):  # duplicate label
            v = v.iloc[0]
        if pd.isna(v):
            return None
        total += float(v)
    return total


def _apply_sign(value: float, sign: str) -> float:
    if sign == "positive":
        return abs(value)
    if sign == "negative":
        return -abs(value)
    return value


def detect_model_fit(sector: str | None, industry: str | None) -> ModelFit | None:
    """Flag companies a free-cash-flow DCF does not suit."""
    ind = industry or ""
    if sector == "Real Estate" and ind.startswith("REIT - "):
        return "reit"
    if sector == "Financial Services":
        if ind.startswith("Banks - "):
            return "bank"
        if ind.startswith("Insurance - "):
            return "insurer"
    return None


def _fill_row(
    spec: RowSpec,
    frames: dict[str, pd.DataFrame | None],
    years: list[pd.Timestamp],
    labels: list[str],
    model_fit: ModelFit | None,
    notes: list[DataNote],
) -> list[float | None]:
    df = frames[spec.statement]
    values: list[float | None] = []
    for when, label in zip(years, labels, strict=True):
        col = _find_column(df, when) if df is not None else None
        raw, used_alt = None, 0
        if col is not None:
            for alt_i, alt in enumerate(spec.sources):
                raw = _lookup(df, col, alt)
                if raw is not None:
                    used_alt = alt_i
                    break
        if raw is not None:
            if used_alt:
                notes.append(DataNote(
                    field=spec.key, period=label, kind="fallback",
                    detail="from " + " + ".join(spec.sources[used_alt]),
                ))
            values.append(round(_apply_sign(raw, spec.sign) / (SCALE if spec.scaled else 1), 3))
        elif col is None:
            notes.append(DataNote(field=spec.key, period=label, kind="missing",
                                  detail=f"no {spec.statement} statement for this year"))
            values.append(None)
        elif spec.na_for_financials and model_fit:
            notes.append(DataNote(field=spec.key, period=label, kind="not_applicable"))
            values.append(None)
        elif spec.zero_if_missing:
            notes.append(DataNote(field=spec.key, period=label, kind="assumed_zero"))
            values.append(0.0)
        else:
            notes.append(DataNote(field=spec.key, period=label, kind="missing"))
            values.append(None)
    if spec.note and any(v is not None for v in values):
        notes.append(DataNote(field=spec.key, kind="definition", detail=spec.note))
    return values


def _company(ticker: str, info: dict, notes: list[DataNote]) -> CompanyInfo:
    price = next(
        (info[k] for k in ("currentPrice", "regularMarketPrice", "previousClose")
         if info.get(k) is not None),
        None,
    )
    price_cur = info.get("currency")
    reporting_cur = info.get("financialCurrency")

    if price_cur in MINOR_UNITS:
        major, divisor = MINOR_UNITS[price_cur]
        if price is not None:
            price = price / divisor
        notes.append(DataNote(
            field="price", kind="price_unit",
            detail=f"quoted in {price_cur}; converted to {major}",
        ))
        price_cur = major
    if price_cur and reporting_cur and price_cur != reporting_cur:
        notes.append(DataNote(
            field="currency", kind="currency",
            detail=f"price in {price_cur}, statements in {reporting_cur}",
        ))

    if price is None:
        notes.append(DataNote(field="price", kind="missing"))
    if not info.get("sharesOutstanding"):
        notes.append(DataNote(field="shares_outstanding", kind="missing"))
    if not info.get("sector"):
        notes.append(DataNote(field="model_fit", kind="missing",
                              detail="no sector, so banks, insurers and REITs are not flagged"))

    fye = info.get("lastFiscalYearEnd")
    return CompanyInfo(
        ticker=ticker,
        name=info.get("longName") or info.get("shortName") or ticker,
        sector=info.get("sector"),
        industry=info.get("industry"),
        price=float(price) if price is not None else None,
        shares_outstanding=(
            float(info["sharesOutstanding"]) if info.get("sharesOutstanding") else None
        ),
        price_currency=price_cur,
        reporting_currency=reporting_cur,
        last_fiscal_year_end=(
            datetime.fromtimestamp(fye, tz=timezone.utc).date() if fye else None
        ),
    )


def build_financials(ticker: str, raw: RawFinancials, *, fetched_at: datetime) -> Financials:
    """Pure transformation from yfinance frames to the template layout."""
    if not _usable(raw.income):
        raise FinancialsUnavailable(f"No annual income statement for {ticker}")
    years = _select_years(raw.income)
    if not years:
        raise FinancialsUnavailable(f"No usable fiscal years for {ticker}")

    notes: list[DataNote] = []
    if len(years) < YEARS:
        notes.append(DataNote(
            field="years", kind="missing", detail=f"only {len(years)} of {YEARS} fiscal years",
        ))

    company = _company(ticker, raw.info, notes)
    model_fit = detect_model_fit(company.sector, company.industry)
    labels = [_year_label(y) for y in years]
    frames = {
        "income": raw.income,
        "balance": raw.balance if _usable(raw.balance) else None,
        "cashflow": raw.cashflow if _usable(raw.cashflow) else None,
    }
    rows = {
        spec.key: _fill_row(spec, frames, years, labels, model_fit, notes)
        for spec in ROW_MAP
    }
    return Financials(
        company=company,
        years=[FiscalYear(label=lab, period_end=y.date()) for lab, y in zip(labels, years)],
        rows=rows,
        model_fit=model_fit,
        notes=notes,
        fetched_at=fetched_at,
    )


# ── Cached entry point ─────────────────────────────────────────────────────────

def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def get_financials(ticker: str) -> Financials:
    """Return the ticker's financials, from the 12-hour cache when fresh.

    Raises FinancialsUnavailable. Failures, including a result without price, shares or
    sector, are not cached, so a short Yahoo outage does not stick for 12 hours.
    """
    key = ticker.strip().upper()
    now = _utcnow()
    with _cache_lock:
        cached = _cache.get(key)
    if cached and now - cached[0] < _TTL:
        return cached[1]

    result = build_financials(key, fetch_raw(key), fetched_at=now)
    c = result.company
    if c.price is not None and c.shares_outstanding and c.sector:
        with _cache_lock:
            _cache[key] = (now, result)
    return result


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()


__all__ = [
    "FinancialsUnavailable",
    "RawFinancials",
    "build_financials",
    "clear_cache",
    "detect_model_fit",
    "fetch_raw",
    "get_financials",
]
