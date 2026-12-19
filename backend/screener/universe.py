"""
screener/universe.py
Builds the cycle's active universe once, when the CIO sets the theme.

yf.screen with an EquityQuery per (sector, region), paged. Keeps only listings on
the config's exchange allow-list (drops OTC, LSE IOB foreign lines, Cboe), then one
listing per company, preferring the exchange listed first in the config (BP.L over
the BP ADR, and BP.L over BP's preference shares). The market-cap cut is left to
stage 1 so small companies still appear with a reason.
"""

import logging
import re
from datetime import date, datetime, timedelta, timezone

import yfinance as yf
from yfinance import EquityQuery

import db.supabase as db
from screener.config import ScreenerConfig

log = logging.getLogger(__name__)

MAX_QUOTES = 5000  # guard against a paging loop that never ends
STALE_QUOTE_DAYS = 14  # no trade for this long: treat the listing as inactive
_NAME_NOISE = {"plc", "inc", "corp", "corporation", "co", "company", "ltd", "limited",
               "the", "sa", "nv", "ag", "lp", "llc"}


def fetch_quotes(sector: str, region: str, page_size: int, screen=yf.screen) -> list[dict]:
    """Every quote yf.screen returns for one sector in one region, all pages."""
    query = EquityQuery("and", [EquityQuery("eq", ["sector", sector]),
                                EquityQuery("eq", ["region", region])])
    quotes: list[dict] = []
    while len(quotes) < MAX_QUOTES:
        page = screen(query, size=page_size, offset=len(quotes),
                      sortField="intradaymarketcap", sortAsc=False)
        batch = page.get("quotes") or []
        quotes += batch
        if not batch or len(quotes) >= (page.get("total") or 0):
            break
    return quotes


def company_key(quote: dict) -> str:
    """Normalised company name, so listings of one company group together."""
    name = (quote.get("longName") or quote.get("shortName") or quote["symbol"]).lower()
    name = re.sub(r"[^a-z0-9 ]", " ", name.replace("p.l.c.", "plc"))
    return " ".join(w for w in name.split() if w not in _NAME_NOISE) or quote["symbol"]


def keep_listing(quote: dict, exchanges: list[str]) -> bool:
    symbol = quote.get("symbol", "")
    if quote.get("quoteType") != "EQUITY" or quote.get("exchange") not in exchanges:
        return False
    # Yahoo tags LSE International Order Book lines as LSE too (0R2Q.L is Chevron);
    # their codes start with a digit, native lines don't
    if symbol.endswith(".L") and symbol[:1].isdigit():
        return False
    return not re.search(r"-P[A-Z]?$", symbol)  # US preferred shares: GLOP-PA


def one_per_company(quotes: list[dict], exchanges: list[str]) -> list[dict]:
    """Best listing per company: preferred exchange, then has a market cap, then size."""
    def rank(q: dict) -> tuple:
        cap = q.get("marketCap")
        return (exchanges.index(q["exchange"]), cap is None, -(cap or 0),
                -(q.get("averageDailyVolume3Month") or 0))

    best: dict[str, dict] = {}
    for q in quotes:
        key = company_key(q)
        if key not in best or rank(q) < rank(best[key]):
            best[key] = q
    return list(best.values())


def listing_status(quote: dict, today: date | None = None) -> str:
    traded = quote.get("regularMarketTime")
    if not traded:
        return "unknown"
    last = datetime.fromtimestamp(traded, tz=timezone.utc).date()
    return "active" if (today or date.today()) - last <= timedelta(days=STALE_QUOTE_DAYS) \
        else "inactive"


def to_row(quote: dict, cycle: str) -> dict:
    ms = quote.get("firstTradeDateMilliseconds")
    first = datetime(1970, 1, 1) + timedelta(milliseconds=ms) if ms is not None else None
    return {
        "cycle": cycle,
        "ticker": quote["symbol"],
        "name": quote.get("longName") or quote.get("shortName"),
        "exchange": quote.get("exchange"),
        "region": quote["_region"],  # the query's region; Yahoo's own field is unreliable
        "sector": quote["_sector"],  # screen quotes carry no sector; the query's sector
        "industry": quote.get("industry"),
        "currency": quote.get("currency"),
        "financial_currency": quote.get("financialCurrency"),
        "market_cap": quote.get("marketCap"),
        "price": quote.get("regularMarketPrice"),
        "avg_volume_3m": quote.get("averageDailyVolume3Month"),
        "first_trade_date": first.date().isoformat() if first else None,
        "listing_status": listing_status(quote),
    }


def build_universe(config: ScreenerConfig, screen=yf.screen) -> list[dict]:
    """Universe rows for config.cycle. No DB access, so it can be tested offline."""
    exchanges = config.universe.exchanges
    kept: list[dict] = []
    for sector in config.theme.sectors:
        for region in config.universe.regions:
            quotes = fetch_quotes(sector, region, config.universe.page_size, screen)
            listed = [q | {"_region": region, "_sector": sector}
                      for q in quotes if keep_listing(q, exchanges)]
            log.info(f"Universe {sector}/{region}: {len(quotes)} quotes, {len(listed)} allowed")
            kept += listed
    return [to_row(q, config.cycle) for q in one_per_company(kept, exchanges)]


def run_universe_build(config: ScreenerConfig) -> int:
    """Build and store the universe for config.cycle; drops listings no longer in it."""
    rows = build_universe(config)
    if not rows:
        log.error("Universe build returned no rows; keeping the stored universe")
        return 0
    db.replace_screener_universe(config.cycle, rows)
    log.info(f"Universe for {config.cycle}: {len(rows)} listings stored")
    return len(rows)
