"""
screener/metrics.py
Metric registry: every metric a filter can name, with its formula, unit and the
text the inspector panel shows. Adding a filter on an existing metric is a config
edit; a new metric is one decorated function here.

Metrics read a CompanyData (universe row + snapshot + cached prices + FX) and
return a number in USD or a ratio, or None when an input is missing. None becomes
UNKNOWN in the engine: a metric never guesses a value to fill the table.
"""

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Callable

from screener.prices import major_currency, to_usd

log = logging.getLogger(__name__)

ADV_WINDOW = 63  # trading days in three months


@dataclass
class CompanyData:
    row: dict  # screener_universe
    snapshot: dict | None  # screener_snapshot, None if not scraped yet
    prices: list[dict]  # [{date, close, volume}] oldest first, trading currency
    rates: dict[str, float]  # USD per major currency unit
    today: date = field(default_factory=date.today)

    @property
    def info(self) -> dict:
        return (self.snapshot or {}).get("info") or {}

    def periods(self, statement: str) -> list[str]:
        """Fiscal period ends of one statement, newest first."""
        return sorted(((self.snapshot or {}).get("statements") or {}).get(statement, {}),
                      reverse=True)

    def line(self, statement: str, name: str, years_back: int = 0) -> float | None:
        periods = self.periods(statement)
        if years_back >= len(periods):
            return None
        return self.snapshot["statements"][statement][periods[years_back]].get(name)

    def fin_usd(self, amount: float | None) -> float | None:
        """A statement amount (reporting currency) in USD."""
        currency = self.info.get("financialCurrency") or self.row.get("financial_currency")
        return to_usd(amount, currency, self.rates)

    def price_usd(self) -> float | None:
        price = self.prices[-1]["close"] if self.prices else self.row.get("price")
        return to_usd(price, self.row.get("currency"), self.rates)


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    unit: str  # usd, pct, pp, x, years, count, flag
    factor: str  # eligibility, value, quality, growth, turnaround
    fn: Callable[[CompanyData], float | None]
    definition: str
    why: str = ""
    limitations: str = ""


REGISTRY: dict[str, Metric] = {}


def metric(key: str, label: str, unit: str, factor: str, definition: str,
           why: str = "", limitations: str = ""):
    def register(fn: Callable[[CompanyData], float | None]):
        REGISTRY[key] = Metric(key, label, unit, factor, fn, definition, why, limitations)
        return fn
    return register


def compute(key: str, data: CompanyData) -> float | None:
    """One metric; a calculation error (e.g. division by zero) is None, never a crash."""
    try:
        value = REGISTRY[key].fn(data)
    except (ArithmeticError, KeyError, TypeError, ValueError) as e:
        log.debug(f"{key} failed for {data.row.get('ticker')}: {e}")
        return None
    return float(value) if value is not None else None


def compute_all(data: CompanyData, keys: set[str] | None = None) -> dict[str, float | None]:
    return {k: compute(k, data) for k in (keys or REGISTRY)}


# ── Stage 1: investability ─────────────────────────────────────────────────────

@metric("market_cap_usd", "Market cap", "usd", "eligibility",
        "Shares outstanding × latest price, in USD.",
        limitations="Falls back to Yahoo's market cap when the share count is missing.")
def market_cap_usd(d: CompanyData) -> float | None:
    shares = d.info.get("sharesOutstanding") or d.info.get("impliedSharesOutstanding")
    price = d.price_usd()
    if shares and price:
        return shares * price
    cap = d.row.get("market_cap")  # in the trading currency's major unit
    return to_usd(cap, major_currency(d.row.get("currency") or "")[0], d.rates)


@metric("adv_usd_3m", "Avg daily traded value (3M)", "usd", "eligibility",
        "Mean of close × volume over the last 63 trading days (no-trade days count as "
        "zero), in USD.",
        limitations="Counts only the primary listing's volume.")
def adv_usd_3m(d: CompanyData) -> float | None:
    # Every day counts, a day with no trades as zero: a line that trades half the
    # time is half as liquid. No volume on any day is a data gap, not "never trades".
    window = d.prices[-ADV_WINDOW:]
    if any(p.get("volume") for p in window):
        value = sum(p["close"] * (p.get("volume") or 0) for p in window) / len(window)
    elif d.row.get("avg_volume_3m") and d.row.get("price"):
        value = d.row["avg_volume_3m"] * d.row["price"]
    else:
        return None
    return to_usd(value, d.row.get("currency"), d.rates)


@metric("listing_active", "Listing active", "flag", "eligibility",
        "1 if the line traded in the last two weeks, 0 if not.")
def listing_active(d: CompanyData) -> float | None:
    return {"active": 1.0, "inactive": 0.0}.get(d.row.get("listing_status"))


# ── Stage 2: historical eligibility ────────────────────────────────────────────

@metric("years_listed", "Years listed", "years", "eligibility",
        "Years since the first trade date Yahoo records (firstTradeDateMilliseconds).",
        limitations="A relisting or ticker change can reset the date.")
def years_listed(d: CompanyData) -> float | None:
    first = d.row.get("first_trade_date")
    return (d.today - date.fromisoformat(str(first))).days / 365.25 if first else None


@metric("reporting_periods", "Annual reports available", "count", "eligibility",
        "Annual income statements with revenue reported.")
def reporting_periods(d: CompanyData) -> float | None:
    return (d.snapshot or {}).get("reporting_periods")
