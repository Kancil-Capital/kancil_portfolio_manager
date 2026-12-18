"""
services/sentiment_service.py
Wraps SentimentPulse Supabase queries + computes analytics (daily aggregates,
lag correlations, stats, keyword cloud) from the articles/sentiments tables.
"""

import logging
import re
from collections import Counter
from datetime import datetime, time, timedelta, timezone
from decimal import ROUND_HALF_EVEN, Decimal

import pandas as pd

import db.supabase as db
import services.market_service as market_service
from db.models import (
    ArticleHit,
    ArticleSentiment,
    DailyMatchCount,
    KeywordCount,
    KeywordSearchResponse,
    LagCorrelation,
    RelatedEntity,
    ScatterPoint,
    SectorSummary,
    SectorTickerRow,
    SentimentDaily,
    SentimentData,
    SentimentStats,
    ThemeTickerRow,
)
from services.stats_utils import (
    align_to_trading_days,
    bonferroni,
    corr_with_significance,
    exchange_dates,
    paired,
)

log = logging.getLogger(__name__)

SIGNIFICANCE_LEVEL = 0.05   # on the Bonferroni-adjusted p-value

STOPWORDS = {
    "the", "a", "an", "in", "on", "at", "for", "to", "of", "and", "or", "but",
    "is", "are", "was", "were", "its", "it", "by", "as", "from", "this", "that",
    "with", "be", "has", "have", "had", "will", "would", "could", "should", "may",
    "might", "not", "no", "new", "after", "before", "over", "up", "down", "out",
    "into", "than", "more", "also", "says", "said", "about", "amid", "how", "why",
    "what", "when", "where", "who", "can", "all", "just", "one", "two", "his",
    "her", "their", "its", "our", "we", "us", "they", "them", "s", "q", "vs",
    "amid", "still", "well", "back", "first", "last", "report", "reports",
}


# ── Keyword extraction ─────────────────────────────────────────────────────────

def _extract_keywords(titles: list[str], top_n: int = 30) -> list[KeywordCount]:
    word_counts: Counter = Counter()
    for title in titles:
        words = re.findall(r"\b[a-zA-Z]{3,}\b", title.lower())
        for word in words:
            if word not in STOPWORDS:
                word_counts[word] += 1
    return [KeywordCount(word=w, count=c) for w, c in word_counts.most_common(top_n)]


# ── Lag correlation ────────────────────────────────────────────────────────────

def _compute_lag_correlations(
    articles: pd.DataFrame,
    price_df: pd.DataFrame | None,
    max_lag: int = 8,
) -> tuple[list[LagCorrelation], list[ScatterPoint]]:
    """Correlate daily sentiment[t] with price return[t+lag], lag in trading days.
    articles has one row per article: `date` (exchange-local, from exchange_dates)
    and `sentiment`; they are put on price_df's trading calendar. A lag counts as
    tested when it has a correlation (enough pairs, neither side constant), and
    p-values are Bonferroni-adjusted for the number of lags tested.
    Returns (correlations, scatter_points); scatter_points are the lag-1 pairs,
    sent only when lag 1 was tested."""
    if price_df is None or len(price_df) < 20:
        return [], []

    returns = price_df["close"].pct_change().rename("ret")
    returns.index = returns.index.normalize()
    sent = align_to_trading_days(articles, returns.index)

    tested: dict[int, tuple[float, float, int]] = {}
    for lag in range(1, max_lag + 1):
        result = corr_with_significance(sent.shift(lag), returns)
        if result is not None:
            tested[lag] = result

    correlations = []
    for lag, (corr, p, n) in tested.items():
        p_adj = round(bonferroni(p, len(tested)), 6)
        correlations.append(LagCorrelation(
            lag=lag,
            correlation=round(corr, 4),
            n=n,
            p_value=p_adj,
            significant=p_adj < SIGNIFICANCE_LEVEL,
        ))

    scatter_points: list[ScatterPoint] = []
    if 1 in tested:
        pair = paired(sent.shift(1), returns).to_numpy(dtype=float)
        scatter_points = [
            ScatterPoint(sentiment=s, next_day_return=r)
            for s, r in zip(pair[:, 0].round(4).tolist(), (pair[:, 1] * 100).round(4).tolist())
        ]
    return correlations, scatter_points


# ── Main service function ──────────────────────────────────────────────────────

def get_sentiment_data(
    ticker: str, days: int = 180, min_confidence: float | None = None
) -> SentimentData | None:
    """
    Build SentimentData for a ticker.
    Queries sentiments via Supabase RPC, aggregates daily stats, computes analytics.
    Returns None if no sentiment data exists.
    """
    # Get ticker metadata for keyword lookup
    ticker_info = db.get_tracked_ticker(ticker)
    if not ticker_info:
        keywords = [ticker]
    else:
        keywords = list(filter(None, [
            ticker_info.get("region"),
            ticker_info.get("sector"),
            ticker_info.get("country"),
        ]))
        if ticker not in keywords:
            keywords.insert(0, ticker)

    end_date = datetime.now(tz=timezone.utc)
    start_date = end_date - timedelta(days=days)

    rows = db.get_sentiments_rpc(keywords, start_date, end_date)
    if not rows:
        return None

    df = pd.DataFrame(rows)
    if df.empty:
        return None

    # Normalise column names (RPC aliases a_timestamp for article timestamp)
    if "a_timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["a_timestamp"], format = "ISO8601", utc = True)
    elif "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"], format = "ISO8601", utc = True)
    else:
        return None

    # Filter to ticker-specific sentiment
    ticker_df = df[df["affected"] == ticker].copy()
    if ticker_df.empty:
        return None

    # Apply confidence filter
    if min_confidence is not None:
        ticker_df = ticker_df[ticker_df["confidence"] >= min_confidence]
        if ticker_df.empty:
            return None

    # Prices first: the download records the exchange timezone, which the lookup
    # after it reads (UTC if the download failed). Each article is dated once in that
    # timezone, for both the daily records and the lag correlation.
    price_df = market_service.get_raw_price_df(ticker, period="1y")
    tz = market_service.get_exchange_timezone(ticker)
    ticker_df = ticker_df.assign(date=exchange_dates(ticker_df["timestamp"], tz))

    # ── Daily aggregation ──────────────────────────────────────────────────────
    daily_records: list[SentimentDaily] = []
    for dt, group in ticker_df.groupby("date"):
        scores = group["sentiment"].values
        pos = int((scores > 0.1).sum())
        neg = int((scores < -0.1).sum())
        neu = len(scores) - pos - neg
        daily_records.append(SentimentDaily(
            date=str(dt.date()),
            mean=round(float(scores.mean()), 4),
            positive=pos,
            neutral=neu,
            negative=neg,
            count=len(scores),
        ))
    daily_records.sort(key=lambda x: x.date)

    # ── Lag correlations ───────────────────────────────────────────────────────
    try:
        lag_correlations, scatter_points = _compute_lag_correlations(
            ticker_df[["date", "sentiment"]], price_df
        )
    except Exception as e:
        log.error(f"Lag correlation failed for {ticker}: {e}")
        lag_correlations, scatter_points = [], []

    # ── Stats ──────────────────────────────────────────────────────────────────
    cutoff_30d = end_date - timedelta(days=30)
    recent_df = ticker_df[ticker_df["timestamp"] >= cutoff_30d.isoformat()]
    mean_30d = float(recent_df["sentiment"].mean()) if not recent_df.empty else 0.0
    median_30d = float(recent_df["sentiment"].median()) if not recent_df.empty else 0.0

    all_scores = ticker_df["sentiment"].values
    total = len(all_scores)
    positive_count = int((all_scores > 0.1).sum())
    negative_count = int((all_scores < -0.1).sum())
    neutral_count = total - positive_count - negative_count
    net_sentiment = float(all_scores.mean())
    sentiment_ratio = positive_count / total if total > 0 else 0.5

    best_lag = None
    best_lag_corr = None
    significant = [c for c in lag_correlations if c.significant]
    if significant:
        best = max(significant, key=lambda x: abs(x.correlation))
        best_lag = best.lag
        best_lag_corr = best.correlation

    stats = SentimentStats(
        mean_30d=round(mean_30d, 4),
        median_30d=round(median_30d, 4),
        net_sentiment=round(net_sentiment, 4),
        total_articles=total,
        positive_count=positive_count,
        neutral_count=neutral_count,
        negative_count=negative_count,
        sentiment_ratio=round(sentiment_ratio, 4),
        best_lag=best_lag,
        best_lag_correlation=best_lag_corr,
    )

    # ── Keywords ───────────────────────────────────────────────────────────────
    titles = ticker_df["title"].dropna().tolist() if "title" in ticker_df.columns else []
    keywords_list = _extract_keywords(titles)

    scores = [round(float(s), 4) for s in all_scores.tolist()]

    return SentimentData(
        daily=daily_records,
        lag_correlations=lag_correlations,
        stats=stats,
        keywords=keywords_list,
        scores=scores,
        scatter_points=scatter_points,
    )


def get_latest_sentiment_score(ticker: str, days: int = 7) -> float | None:
    """Return the mean sentiment score for the last N days. Used in calendar."""
    ticker_info = db.get_tracked_ticker(ticker)
    keywords = [ticker]
    if ticker_info:
        keywords = list(filter(None, [
            ticker_info.get("region"),
            ticker_info.get("sector"),
            ticker_info.get("country"),
        ]))
        if ticker not in keywords:
            keywords.insert(0, ticker)

    end_date = datetime.now(tz=timezone.utc)
    start_date = end_date - timedelta(days=days)
    rows = db.get_sentiments_rpc(keywords, start_date, end_date)
    if not rows:
        return None

    df = pd.DataFrame(rows)
    ticker_df = df[df["affected"] == ticker] if "affected" in df.columns else df
    if ticker_df.empty:
        return None

    return round(float(ticker_df["sentiment"].mean()), 4)


# ── Keyword search ─────────────────────────────────────────────────────────────

# yfinance sector (tracked_tickers.sector) → the sentiment model's sector label
# (core.sentiment.SECTOR_KEYWORDS). Basic Materials and Utilities have no label.
YF_SECTOR_TO_MODEL = {
    "technology": "Technology",
    "healthcare": "Healthcare",
    "financial services": "Financials",
    "energy": "Energy",
    "consumer cyclical": "Consumer",
    "consumer defensive": "Consumer",
    "real estate": "Real Estate",
    "industrials": "Industrials",
    "communication services": "Communication Services",
}

def _model_labels() -> tuple[set[str], set[str]]:
    """(sector labels, region labels) the sentiment model writes to sentiments.affected.
    Imported here, not at module level: core.sentiment imports torch, spaCy and
    transformers (it loads no model on import, but the imports alone are heavy)."""
    from core.sentiment import REGION_MAPPINGS, SECTOR_KEYWORDS
    return set(SECTOR_KEYWORDS), set(REGION_MAPPINGS.values())


def _r(x) -> float | None:
    """Round to 4 dp, half to even, on the decimal value: the SQL means are exact,
    and round(float) would round their binary approximation (-0.05495 is stored
    as -0.054949999…, so it gives -0.0549, not -0.055). None for missing or NaN,
    so the JSON never carries NaN."""
    if x is None or pd.isna(x):
        return None
    return float(Decimal(repr(float(x))).quantize(Decimal("0.0001"), ROUND_HALF_EVEN))


def _parse_ts(values: pd.Series) -> pd.Series:
    return pd.to_datetime(values, format="ISO8601", utc=True)


def _match_sectors(q: str, tracked_sectors: set[str], model_sectors: set[str]) -> list[str]:
    """The tracked yfinance sectors q names exactly (case-insensitive), or [] for a
    theme search:
    1. q equals a tracked sector;
    2. q equals a model sector label: every tracked sector that maps to it
       ("Consumer" → Consumer Cyclical + Consumer Defensive).
    Partial names ("tech", "health") are themes: they're common words in news."""
    ql = q.lower()
    by_lower = {s.lower(): s for s in tracked_sectors}
    if ql in by_lower:
        return [by_lower[ql]]
    for label in model_sectors:
        if label.lower() == ql:
            return sorted(s for s in tracked_sectors if YF_SECTOR_TO_MODEL.get(s.lower()) == label)
    return []


def window_start(end: datetime, days: int) -> datetime:
    """Midnight UTC starting a window of `days` whole UTC days that ends with
    end's day (included, up to end): days=7 on a Monday afternoon starts on the
    Tuesday before. Every number and daily bar uses this window."""
    first_day = end.astimezone(timezone.utc).date() - timedelta(days=days - 1)
    return datetime.combine(first_day, time.min, tzinfo=timezone.utc)


def oldest_scrape(tracked: list[dict]) -> datetime | None:
    """The oldest last_scraped among sentiment-ready tickers, or None if none has
    one. The newest would let one on-demand scrape hide a failed daily run; the
    oldest says how far back every ready ticker's news is complete. Tickers whose
    first scrape is still running are left out: they'd look stale until it ends."""
    stamps = _parse_ts(pd.Series(
        [r.get("last_scraped") for r in tracked if r.get("sentiment_ready")], dtype=object,
    )).dropna()
    return None if stamps.empty else stamps.min().to_pydatetime()


def _theme_search(
    q: str, tracked: dict[str, dict], start: datetime, end: datetime,
    min_confidence: float, limit: int, sector_labels: set[str], region_labels: set[str],
) -> dict:
    """The theme view, from one search_sentiment call (aggregated in SQL)."""
    found = db.search_sentiment(q, start, end, min_confidence, limit)
    per_affected = {p["affected"]: p for p in found["per_affected"]}
    baseline = {b["affected"]: b for b in found["baseline"]}

    # ── tracked tickers in the matches, vs the rest of their news ──────────────
    ticker_rows = []
    for ticker, p in per_affected.items():
        if ticker not in tracked:
            continue
        other = baseline.get(ticker)
        mean_other = other["mean"] if other else None
        ticker_rows.append(ThemeTickerRow(
            ticker=ticker,
            name=tracked[ticker].get("name") or ticker,
            match_count=p["match_count"],
            mean_in_matches=_r(p["mean_score"]),
            mean_in_other_news=_r(mean_other),
            other_news_count=other["count"] if other else 0,
            gap=_r(p["mean_score"] - mean_other) if mean_other is not None else None,
            avg_confidence=_r(p["avg_conf"]),
            pending=not tracked[ticker].get("sentiment_ready"),
        ))
    ticker_rows.sort(key=lambda r: (-r.match_count, r.ticker))

    # ── model sector/region labels; untracked tickers are ignored ──────────────
    related = [
        RelatedEntity(
            name=label,
            kind="sector" if label in sector_labels else "region",
            match_count=p["match_count"],
            mean=_r(p["mean_score"]),
        )
        for label, p in per_affected.items()
        if label in sector_labels | region_labels and label not in tracked
    ]
    related.sort(key=lambda r: (-r.match_count, r.name))

    def kind(affected: str) -> str:
        if affected in tracked:
            return "ticker"
        if affected in sector_labels:
            return "sector"
        return "region" if affected in region_labels else "other"

    articles = [
        ArticleHit(
            id=str(a["id"]),
            title=a["title"],
            url=a["url"],
            source=a["source"],
            timestamp=a["timestamp"],
            title_match=a["title_match"],
            sentiments=[
                ArticleSentiment(affected=t["affected"], kind=kind(t["affected"]),
                                 score=_r(t["score"]), confidence=_r(t["confidence"]))
                for t in a["tags"]
            ],
        )
        for a in found["top_articles"]
    ]

    return dict(total_matches=found["total_matches"], tickers=ticker_rows, related=related,
                daily=[DailyMatchCount(**d) for d in found["daily"]], articles=articles)


def _sector_search(
    sectors: list[str], tracked: dict[str, dict], start: datetime, end: datetime,
    min_confidence: float, sector_labels: set[str],
) -> dict:
    """The sector view, from one sector_sentiment call (aggregated in SQL)."""
    members = {t: row for t, row in tracked.items() if row.get("sector") in sectors}
    labels = {YF_SECTOR_TO_MODEL.get(s.lower()) for s in sectors}
    model_label = next(iter(labels)) if len(labels) == 1 else None
    if model_label not in sector_labels:
        model_label = None

    wanted = sorted(members) + ([model_label] if model_label else [])
    found = db.sector_sentiment(wanted, start, end, min_confidence)
    stats = {p["affected"]: p for p in found["per_affected"]}
    means = {t: stats.get(t, {}).get("mean") for t in members}

    sector_rows = []
    for ticker in members:
        st = stats.get(ticker, {})
        mean, last, prev = means[ticker], st.get("last7_mean"), st.get("prev7_mean")
        others = [m for t, m in means.items() if t != ticker and m is not None]
        sector_rows.append(SectorTickerRow(
            ticker=ticker,
            name=members[ticker].get("name") or ticker,
            mean=_r(mean),
            avg_confidence=_r(st.get("avg_conf")),
            article_count=st.get("count", 0),
            trend_7d=_r(last - prev) if last is not None and prev is not None else None,
            vs_sector=_r(mean - sum(others) / len(others)) if mean is not None and others else None,
            pending=not members[ticker].get("sentiment_ready"),
        ))
    sector_rows.sort(key=lambda r: (-r.article_count, r.ticker))

    label = stats.get(model_label, {}) if model_label else {}
    summary = SectorSummary(
        sectors=sorted(sectors),
        model_label=model_label,
        article_count=label.get("count", 0),
        mean=_r(label.get("mean")),
    )
    return dict(total_matches=found["total_matches"], sector=summary, sector_rows=sector_rows)


def search_keyword(
    q: str, days: int, min_confidence: float, mode: str = "auto", limit: int = 20
) -> KeywordSearchResponse:
    """Search stored news for q over the last `days` whole UTC days (window_start).
    In mode "auto", a q naming a tracked sector or model sector label exactly gives
    the sector view (match_type "sector"); anything else, and every q in mode
    "theme", gives the theme view over articles whose title or body matches q.
    Tickers and company names are resolved in the frontend.
    min_confidence filters the sentiment rows behind every number and each article's
    sentiments list, never which articles match: total_matches, daily and articles
    cover every matching article.
    A theme q made only of exclusions ("-recall") raises APIError 22023 from the DB.
    DB calls: tracked_tickers, then one RPC: sector_sentiment or search_sentiment."""
    q = q.strip()
    tracked_rows = db.get_all_tracked_tickers(exclude_untracked=True)
    tracked = {r["ticker"]: r for r in tracked_rows}

    sector_labels, region_labels = _model_labels()
    end = datetime.now(tz=timezone.utc)
    start = window_start(end, days)
    tracked_sectors = {r["sector"] for r in tracked.values() if r.get("sector")}
    sectors = _match_sectors(q, tracked_sectors, sector_labels) if mode == "auto" else []

    base = dict(query=q, days=days, min_confidence=min_confidence,
                last_updated=oldest_scrape(tracked_rows),
                tickers=[], related=[], daily=[], articles=[], sector=None, sector_rows=[])
    if sectors:
        result = _sector_search(sectors, tracked, start, end, min_confidence, sector_labels)
        return KeywordSearchResponse(**(base | result), match_type="sector")
    result = _theme_search(q, tracked, start, end, min_confidence, limit,
                           sector_labels, region_labels)
    return KeywordSearchResponse(**(base | result), match_type="theme")
