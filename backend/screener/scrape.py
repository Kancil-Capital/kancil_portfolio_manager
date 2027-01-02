"""
screener/scrape.py
Cycle scrape: company info and annual statements for every listing in the active
universe, stored once per cycle in screener_snapshot. Statements are re-scraped
only after a company reports (screener/refresh.py); prices are separate.

Only the fields and statement lines the metrics use are kept. Values stay in the
company's reporting currency; conversion to USD happens in the metrics.
"""

import logging
import math
import time
from datetime import datetime, timezone

import pandas as pd
import yfinance as yf

import db.supabase as db
import services.market_service as market_service
from screener.config import ScreenerConfig

log = logging.getLogger(__name__)

PAUSE_S = 0.5  # between companies, to stay clear of Yahoo's rate limit

INFO_FIELDS = ["sharesOutstanding", "impliedSharesOutstanding", "industry", "country",
               "currency", "financialCurrency", "forwardEps"]

STATEMENT_LINES = {
    "income": ("income_stmt", [
        "Total Revenue", "Gross Profit", "Operating Income", "EBIT", "EBITDA", "Normalized EBITDA",
        "Net Income", "Net Income Common Stockholders", "Interest Expense",
        "Diluted EPS", "Tax Rate For Calcs",
    ]),
    "balance": ("balance_sheet", [
        "Stockholders Equity", "Total Debt", "Cash And Cash Equivalents",
        "Cash Cash Equivalents And Short Term Investments", "Ordinary Shares Number",
    ]),
    "cashflow": ("cashflow", ["Free Cash Flow", "Operating Cash Flow", "Capital Expenditure"]),
}


def statement_to_json(df: pd.DataFrame | None, lines: list[str]) -> dict:
    """{"YYYY-MM-DD": {line: value}} for the wanted lines, skipping missing values."""
    if df is None or df.empty:
        return {}
    out: dict[str, dict[str, float]] = {}
    for period in df.columns:
        values = {
            line: float(df.at[line, period])
            for line in lines
            if line in df.index and pd.notna(df.at[line, period])
            and math.isfinite(float(df.at[line, period]))
        }
        if values:
            out[pd.Timestamp(period).date().isoformat()] = values
    return out


def reporting_periods(statements: dict) -> int:
    """Annual periods with revenue reported: the history the growth metrics can use."""
    return sum("Total Revenue" in v for v in statements.get("income", {}).values())


def forward_revenue_growth(t) -> float | None:
    """Analysts' growth estimate for next fiscal year; None without coverage. A failed
    request only loses this field, not the company's snapshot."""
    try:
        growth = float(t.revenue_estimate.at["+1y", "growth"])
    except Exception as e:  # no estimates, or Yahoo refused the extra request
        log.debug(f"No revenue estimate for {getattr(t, 'ticker', '?')}: {e}")
        return None
    return growth if math.isfinite(growth) else None


def scrape_listing(ticker: str, cycle: str, ticker_factory=yf.Ticker) -> dict:
    """One screener_snapshot row for a listing. Raises if Yahoo returns nothing."""
    t = ticker_factory(ticker)
    info = t.info or {}
    statements = {
        key: statement_to_json(getattr(t, attr), lines)
        for key, (attr, lines) in STATEMENT_LINES.items()
    }
    if not info and not any(statements.values()):
        raise ValueError(f"no info or statements for {ticker}")

    info = info | {"forwardRevenueGrowth": forward_revenue_growth(t)}
    upcoming = market_service.get_upcoming_earnings([ticker], days_ahead=365)
    return {
        "cycle": cycle,
        "ticker": ticker,
        "info": {k: info[k] for k in [*INFO_FIELDS, "forwardRevenueGrowth"]
                 if info.get(k) is not None},
        "statements": statements,
        "reporting_periods": reporting_periods(statements),
        "next_earnings_date": upcoming[0]["earnings_date"] if upcoming else None,
        "scraped_at": datetime.now(timezone.utc).isoformat(),
    }


def scrape_tickers(tickers: list[str], cycle: str) -> int:
    """Scrape and store each ticker; a failure is logged and skipped. Returns stored count."""
    stored = 0
    for i, ticker in enumerate(tickers):
        try:
            db.upsert_screener_snapshot(scrape_listing(ticker, cycle))
            stored += 1
        except Exception as e:
            log.warning(f"Screener scrape failed for {ticker}: {e}")
        if i < len(tickers) - 1:
            time.sleep(PAUSE_S)
    return stored


def run_cycle_scrape(config: ScreenerConfig, only_missing: bool = True) -> int:
    """Scrape the cycle's universe. By default skips listings already scraped this cycle."""
    universe = [r["ticker"] for r in db.get_screener_universe(config.cycle)]
    done = {r["ticker"] for r in db.get_screener_snapshots(config.cycle)} if only_missing else set()
    todo = [t for t in universe if t not in done]
    log.info(f"Screener cycle scrape {config.cycle}: {len(todo)} of {len(universe)} to scrape")
    return scrape_tickers(todo, config.cycle)
