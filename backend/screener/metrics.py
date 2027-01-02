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
    unit: str  # usd, pct, pp, x, num, years, count, flag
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


# ── Pathway metrics, computed from statements, price and FX ───────────────────
# Ratios of two statement lines need no FX (same currency); ratios against the
# market cap convert the statement amount to USD first.

def _ebit(d: CompanyData, years_back: int = 0) -> float | None:
    ebit = d.line("income", "EBIT", years_back)
    return ebit if ebit is not None else d.line("income", "Operating Income", years_back)


def _growth(now: float | None, before: float | None) -> float | None:
    return (now - before) / abs(before) if now is not None and before else None


def _positive(value: float | None) -> float | None:
    return value if value is not None and value > 0 else None


def _margin(d: CompanyData, years_back: int = 0) -> float | None:
    return d.line("income", "Operating Income", years_back) / \
        _positive(d.line("income", "Total Revenue", years_back))


@metric("roic", "ROIC", "pct", "quality",
        "EBIT × (1 − tax rate) ÷ (total debt + equity − cash), latest year.",
        why="High returns on the capital invested suggest a durable advantage.",
        limitations="Unknown when the tax rate or invested capital is missing or negative.")
def roic(d: CompanyData) -> float | None:
    invested = (d.line("balance", "Total Debt") or 0) + d.line("balance", "Stockholders Equity") \
        - (d.line("balance", "Cash And Cash Equivalents") or 0)
    return _ebit(d) * (1 - d.line("income", "Tax Rate For Calcs")) / _positive(invested)


@metric("roe", "ROE", "pct", "quality",
        "Net income ÷ average shareholders' equity (latest two year ends).",
        why="Profit earned on the capital shareholders have put in.",
        limitations="Leverage and buybacks shrink equity and inflate ROE.")
def roe(d: CompanyData) -> float | None:
    years = (d.line("balance", "Stockholders Equity", i) for i in (0, 1))
    equity = [e for e in years if e is not None]
    if any(e <= 0 for e in equity):  # averaging -5 with 150 would look like a healthy base
        return None
    return d.line("income", "Net Income") / (sum(equity) / len(equity))


@metric("debt_to_equity", "Debt / equity", "x", "quality",
        "Total debt ÷ shareholders' equity.",
        limitations="Unknown when equity is negative.")
def debt_to_equity(d: CompanyData) -> float | None:
    return d.line("balance", "Total Debt") / _positive(d.line("balance", "Stockholders Equity"))


@metric("interest_cover", "Interest cover", "x", "quality",
        "EBIT ÷ interest expense.",
        limitations="Unknown for companies that report no interest expense.")
def interest_cover(d: CompanyData) -> float | None:
    return _ebit(d) / _positive(abs(d.line("income", "Interest Expense") or 0))


@metric("net_debt_to_ebitda", "Net debt / EBITDA", "x", "quality",
        "(Total debt − cash and equivalents) ÷ EBITDA, latest year.",
        why="Years of operating earnings needed to pay off debt after using cash.",
        limitations="Negative means net cash. Unknown when EBITDA is negative. Short-term "
                    "investments are not counted as cash, so cash-rich firms look more indebted.")
def net_debt_to_ebitda(d: CompanyData) -> float | None:
    debt = d.line("balance", "Total Debt")
    cash = d.line("balance", "Cash And Cash Equivalents")
    if debt is None and cash is None:  # no balance sheet is not the same as no debt
        return None
    return ((debt or 0) - (cash or 0)) / _positive(_ebitda(d))


def _ebitda(d: CompanyData) -> float | None:
    return d.line("income", "EBITDA") or d.line("income", "Normalized EBITDA")


def _ev_usd(d: CompanyData) -> float:
    return compute("market_cap_usd", d) + d.fin_usd(d.line("balance", "Total Debt") or 0) \
        - d.fin_usd(d.line("balance", "Cash And Cash Equivalents") or 0)


@metric("ev_ebitda", "EV / EBITDA", "x", "value",
        "(Market cap + total debt − cash) ÷ EBITDA, all in USD.",
        why="Price of the whole business relative to operating earnings.",
        limitations="Negative when EBITDA is negative. In cyclicals EBITDA peaks with "
                    "the cycle, so EV/EBITDA looks lowest at the top.")
def ev_ebitda(d: CompanyData) -> float | None:
    return _ev_usd(d) / d.fin_usd(_ebitda(d))


@metric("ev_revenue", "EV / Revenue", "x", "value",
        "(Market cap + total debt − cash) ÷ revenue, latest year, all in USD.",
        why="Values companies whose earnings are negative or depressed by investment.",
        limitations="Ignores profitability: a low multiple can mean thin margins.")
def ev_revenue(d: CompanyData) -> float | None:
    return _ev_usd(d) / _positive(d.fin_usd(d.line("income", "Total Revenue")))


@metric("fcf_yield", "FCF yield", "pct", "value",
        "Free cash flow (latest year, USD) ÷ market cap.",
        why="Cash the business generates relative to its price.")
def fcf_yield(d: CompanyData) -> float | None:
    return d.fin_usd(d.line("cashflow", "Free Cash Flow")) / compute("market_cap_usd", d)


@metric("pb", "P / B", "x", "value", "Market cap ÷ shareholders' equity (USD).",
        limitations="Unknown when equity is negative.")
def pb(d: CompanyData) -> float | None:
    return compute("market_cap_usd", d) / _positive(d.fin_usd(d.line("balance",
                                                                       "Stockholders Equity")))


@metric("pe", "P / E", "x", "value", "Market cap ÷ net income (USD), trailing year.",
        limitations="Unknown when earnings are negative. Lowest at the profit peak in "
                    "cyclicals, just before earnings fall.")
def pe(d: CompanyData) -> float | None:
    earnings = d.line("income", "Net Income Common Stockholders") or d.line("income", "Net Income")
    return compute("market_cap_usd", d) / _positive(d.fin_usd(earnings))


@metric("forward_pe", "Forward P / E", "x", "value",
        "Latest price ÷ analysts' average EPS estimate for next fiscal year.",
        why="Prices the business on expected earnings rather than last year's.",
        limitations="Unknown without analyst coverage or when a loss is expected. Estimates "
                    "are adjusted EPS, often before stock-based pay, and date from the last "
                    "scrape.")
def forward_pe(d: CompanyData) -> float | None:
    # Yahoo gives forward EPS in the trading currency's major unit (GBP for a GBp line)
    eps = to_usd(d.info.get("forwardEps"), major_currency(d.row.get("currency") or "")[0],
                 d.rates)
    return d.price_usd() / _positive(eps)


@metric("revenue_cagr_3y", "Revenue CAGR (3Y)", "pct", "growth",
        "Compound annual revenue growth from three years ago to the latest year.",
        limitations="Needs four annual reports; unknown with fewer.")
def revenue_cagr_3y(d: CompanyData) -> float | None:
    start = _positive(d.line("income", "Total Revenue", 3))
    return (d.line("income", "Total Revenue") / start) ** (1 / 3) - 1


@metric("forward_revenue_growth", "Forward revenue growth", "pct", "growth",
        "Analysts' average estimate of next fiscal year's revenue vs this fiscal year's.",
        why="Shows whether past growth is expected to continue.",
        limitations="Unknown without analyst coverage. Estimates date from the last scrape.")
def forward_revenue_growth(d: CompanyData) -> float | None:
    return d.info.get("forwardRevenueGrowth")


@metric("eps_growth", "EPS growth", "pct", "growth",
        "Diluted EPS, latest year vs the year before (net income if EPS is missing).")
def eps_growth(d: CompanyData) -> float | None:
    line = "Diluted EPS" if d.line("income", "Diluted EPS") is not None else "Net Income"
    return _growth(d.line("income", line), d.line("income", line, 1))


@metric("gross_margin", "Gross margin", "pct", "growth",
        "Gross profit ÷ revenue, latest year.",
        why="What is left from each sale to fund growth and profit; a sign of pricing power.",
        limitations="Companies classify cost of sales differently.")
def gross_margin(d: CompanyData) -> float | None:
    return d.line("income", "Gross Profit") / _positive(d.line("income", "Total Revenue"))


@metric("rule_of_40", "Rule of 40", "num", "growth",
        "Revenue growth (latest year vs the year before) + free cash flow margin, in "
        "percentage points: 25% growth and a 15% margin score 40.",
        why="Shows whether growth and cash generation are balanced.",
        limitations="Built for software; one acquisition or capex year can swing it.")
def rule_of_40(d: CompanyData) -> float | None:
    revenue = _positive(d.line("income", "Total Revenue"))
    growth = _growth(revenue, _positive(d.line("income", "Total Revenue", 1)))
    return (growth + d.line("cashflow", "Free Cash Flow") / revenue) * 100


@metric("operating_margin", "Operating margin", "pct", "growth",
        "Operating income ÷ revenue, latest year.")
def operating_margin(d: CompanyData) -> float | None:
    return _margin(d)


@metric("operating_margin_change", "Operating margin change", "pp", "turnaround",
        "Operating margin this year minus last year, in percentage points.")
def operating_margin_change(d: CompanyData) -> float | None:
    return _margin(d) - _margin(d, 1)


@metric("fcf_growth", "FCF growth", "pct", "turnaround",
        "Free cash flow, latest year vs the year before.",
        limitations="Unknown when last year's free cash flow was zero.")
def fcf_growth(d: CompanyData) -> float | None:
    return _growth(d.line("cashflow", "Free Cash Flow"), d.line("cashflow", "Free Cash Flow", 1))


MOMENTUM_SKIP = 21  # skip the latest month, where short-term reversal dominates


@metric("momentum_12_1", "12-1M risk-adj. return", "num", "momentum",
        "Return over the past year excluding the latest month, divided by its annualised "
        "volatility, from cached daily prices.",
        why="Recent winners tend to keep outperforming in the medium term.",
        limitations="Momentum can reverse sharply at market turning points.")
def momentum_12_1(d: CompanyData) -> float | None:
    closes = [p["close"] for p in d.prices]
    if len(closes) < 200:  # under ~10 months of history
        return None
    window = closes[: len(closes) - MOMENTUM_SKIP]
    daily = [b / a - 1 for a, b in zip(window, window[1:])]
    mean = sum(daily) / len(daily)
    vol = (sum((r - mean) ** 2 for r in daily) / (len(daily) - 1)) ** 0.5 * 252 ** 0.5
    return (window[-1] / window[0] - 1) / vol


# P/E and P/B are only displayed, and P/E is unknown for any loss-making company, so
# counting them would call complete data incomplete (a test keeps this in step with
# the config's descriptive filters)
DISPLAY_ONLY = {"pe", "pb"}


@metric("data_completeness", "Data completeness", "pct", "eligibility",
        "Share of the metrics pathways decide on that could be calculated.")
def data_completeness(d: CompanyData) -> float | None:
    if not d.snapshot:
        return None
    keys = [k for k, m in REGISTRY.items()
            if m.factor not in ("eligibility", "momentum") and k not in DISPLAY_ONLY]
    return sum(compute(k, d) is not None for k in keys) / len(keys)
