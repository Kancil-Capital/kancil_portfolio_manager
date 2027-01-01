"""
screener/prices.py
Prices on demand, cached in price_cache for 24 hours (same idea as eps_service's DB
cache, shorter TTL), plus conversion of any amount to USD.

Stale or missing tickers are fetched together with one yf.download per batch. If
Yahoo fails, a stale cached series is still returned rather than nothing.

Currencies: LSE quotes in pence (GBp/GBX), so divide by 100 before FX. FX rates
are cached series too (GBPUSD=X). A company that reports in USD but trades in GBp
needs both: statements are already USD, the price is not.
"""

import logging
from datetime import datetime, timedelta, timezone

import pandas as pd
import yfinance as yf

import db.supabase as db

log = logging.getLogger(__name__)

CACHE_TTL = timedelta(hours=24)
HISTORY_PERIOD = "1y"
BATCH = 100
# minor-unit currency codes Yahoo uses -> (major currency, units per major unit)
MINOR_UNITS = {"GBp": ("GBP", 100), "GBX": ("GBP", 100), "ZAc": ("ZAR", 100),
               "ILA": ("ILS", 100)}


def major_currency(currency: str) -> tuple[str, float]:
    return MINOR_UNITS.get(currency, (currency.upper(), 1))


def fx_ticker(major: str) -> str:
    return f"{major}USD=X"


def _is_fresh(row: dict, now: datetime) -> bool:
    fetched = datetime.fromisoformat(row["fetched_at"].replace("Z", "+00:00"))
    return now - fetched < CACHE_TTL


def series_from_df(df: pd.DataFrame | None) -> list[dict]:
    """[{date, close, volume}] oldest first, skipping days with no close."""
    if df is None or df.empty or "Close" not in df:
        return []
    df = df.dropna(subset=["Close"]).sort_index()
    return [{"date": pd.Timestamp(i).date().isoformat(), "close": float(r["Close"]),
             "volume": float(r["Volume"]) if pd.notna(r.get("Volume")) else 0.0}
            for i, r in df.iterrows()]


def _download(tickers: list[str], download) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for i in range(0, len(tickers), BATCH):
        batch = tickers[i:i + BATCH]
        try:
            df = download(batch, period=HISTORY_PERIOD, auto_adjust=True, group_by="ticker",
                          progress=False, threads=True)
        except Exception as e:
            log.error(f"Price download failed for {len(batch)} tickers: {e}")
            continue
        for t in batch:
            has = isinstance(df.columns, pd.MultiIndex) and t in df.columns.get_level_values(0)
            out[t] = series_from_df(df[t] if has else None)
    return out


def get_series_many(tickers: list[str], download=yf.download) -> dict[str, list[dict]]:
    """Price series per ticker: fresh cache, else Yahoo, else stale cache, else absent.
    A ticker Yahoo has no prices for is cached as an empty series, so it isn't asked
    for again until the cache expires; a download that errors is not cached. A rate
    limited ticker often comes back empty rather than as an error, so an empty result
    never replaces a good cached series: that row is left alone and retried next time."""
    if not tickers:
        return {}
    now = datetime.now(timezone.utc)
    cached = {r["ticker"]: r for r in db.get_price_cache(tickers)}
    result = {t: r["series"] for t, r in cached.items() if _is_fresh(r, now)}
    stale = [t for t in tickers if t not in result]
    if stale:
        fetched = _download(stale, download)  # tickers in a failed batch are left out
        rows = [{"ticker": t, "series": s, "fetched_at": now.isoformat()}
                for t, s in fetched.items() if s or not (t in cached and cached[t]["series"])]
        if rows:
            db.upsert_price_cache(rows)
        for t in stale:
            result[t] = fetched.get(t) or (cached[t]["series"] if t in cached else [])
        log.info(f"Prices: {len(tickers) - len(stale)} cached, {len(rows)} fetched")
    return {t: s for t, s in result.items() if s}


def fx_rates(currencies: set[str], download=yf.download) -> dict[str, float]:
    """USD per one unit of each major currency, from the latest cached close."""
    majors = {major_currency(c)[0] for c in currencies if c} - {"USD"}
    series = get_series_many(sorted(fx_ticker(m) for m in majors), download)
    rates = {"USD": 1.0}
    for m in majors:
        s = series.get(fx_ticker(m))
        if s:
            rates[m] = s[-1]["close"]
    return rates


def to_usd(amount: float | None, currency: str | None, rates: dict[str, float]) -> float | None:
    """Amount in `currency` (minor units allowed, e.g. GBp) in USD; None if unknown."""
    if amount is None or not currency:
        return None
    major, units = major_currency(currency)
    rate = rates.get(major)
    return amount / units * rate if rate is not None else None
