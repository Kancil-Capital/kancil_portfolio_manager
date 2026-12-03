"""
services/sentiment_service.py
Wraps SentimentPulse Supabase queries + computes analytics (daily aggregates,
lag correlations, stats, keyword cloud) from the articles/sentiments tables.
"""

import logging
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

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
SECTOR_PREFIX_MIN = 3

_HIT_COLUMNS = ["article_id", "title", "url", "source", "a_timestamp", "affected",
                "score", "confidence", "rank", "title_match"]
_ROW_COLUMNS = ["article_id", "affected", "score", "confidence", "timestamp"]


def _model_labels() -> tuple[set[str], set[str]]:
    """(sector labels, region labels) the sentiment model writes to sentiments.affected.
    Imported here, not at module level: core.sentiment imports torch, spaCy and
    transformers (it loads no model on import, but the imports alone are heavy)."""
    from core.sentiment import REGION_MAPPINGS, SECTOR_KEYWORDS
    return set(SECTOR_KEYWORDS), set(REGION_MAPPINGS.values())


def _r(x) -> float | None:
    """Round to 4 dp; None for missing or NaN, so the JSON never carries NaN."""
    if x is None or pd.isna(x):
        return None
    return round(float(x), 4)


def _parse_ts(values: pd.Series) -> pd.Series:
    return pd.to_datetime(values, format="ISO8601", utc=True)


def _match_sectors(q: str, tracked_sectors: set[str], model_sectors: set[str]) -> list[str]:
    """The tracked yfinance sectors q names, or [] for a theme search:
    1. q equals a tracked sector (case-insensitive);
    2. q equals a model sector label: every tracked sector that maps to it
       ("Consumer" → Consumer Cyclical + Consumer Defensive);
    3. q (3+ chars) is a prefix of exactly one tracked sector. Ambiguous → []."""
    ql = q.lower()
    by_lower = {s.lower(): s for s in tracked_sectors}
    if ql in by_lower:
        return [by_lower[ql]]
    for label in model_sectors:
        if label.lower() == ql:
            return sorted(s for s in tracked_sectors if YF_SECTOR_TO_MODEL.get(s.lower()) == label)
    if len(ql) >= SECTOR_PREFIX_MIN:
        found = [s for s in tracked_sectors if s.lower().startswith(ql)]
        if len(found) == 1:
            return found
    return []


def _theme_search(
    q: str, tracked: dict[str, dict], start: datetime, end: datetime,
    min_confidence: float, limit: int, sector_labels: set[str], region_labels: set[str],
) -> dict:
    # `matches` is every (article, affected) row whose article text matches q: it
    # decides which articles count. `hits` keeps the rows at or above min_confidence:
    # it feeds every number and each article's sentiments list.
    matches = pd.DataFrame(db.search_articles(q, start, end), columns=_HIT_COLUMNS)
    matches["timestamp"] = _parse_ts(matches["a_timestamp"])
    match_ids = set(matches["article_id"])
    hits = matches[matches["confidence"] >= min_confidence]

    # ── tracked tickers in the matches, vs the rest of their news ──────────────
    tracked_hits = hits[hits["affected"].isin(tracked)]
    tickers_found = sorted(tracked_hits["affected"].unique())
    other = pd.DataFrame(
        db.get_sentiment_rows(tickers_found, start, end) if tickers_found else [],
        columns=_ROW_COLUMNS,
    )
    other = other[(other["confidence"] >= min_confidence) & ~other["article_id"].isin(match_ids)]
    other_stats = other.groupby("affected")["score"].agg(["mean", "count"])

    ticker_rows = []
    for ticker, g in tracked_hits.groupby("affected"):
        mean_in = g["score"].mean()
        has_other = ticker in other_stats.index
        mean_other = other_stats.at[ticker, "mean"] if has_other else None
        ticker_rows.append(ThemeTickerRow(
            ticker=ticker,
            name=tracked[ticker].get("name") or ticker,
            match_count=g["article_id"].nunique(),
            mean_in_matches=_r(mean_in),
            mean_in_other_news=_r(mean_other),
            other_news_count=int(other_stats.at[ticker, "count"]) if has_other else 0,
            gap=_r(mean_in - mean_other) if mean_other is not None else None,
            avg_confidence=_r(g["confidence"].mean()),
            pending=not tracked[ticker].get("sentiment_ready"),
        ))
    ticker_rows.sort(key=lambda r: (-r.match_count, r.ticker))

    # ── model sector/region labels; untracked tickers are ignored ──────────────
    labels = sector_labels | region_labels
    is_label = hits["affected"].isin(labels) & ~hits["affected"].isin(tracked)
    related = [
        RelatedEntity(
            name=label,
            kind="sector" if label in sector_labels else "region",
            match_count=g["article_id"].nunique(),
            mean=_r(g["score"].mean()),
        )
        for label, g in hits[is_label].groupby("affected")
    ]
    related.sort(key=lambda r: (-r.match_count, r.name))

    # ── one row per matching article, whatever its confidence ──────────────────
    per_article = (
        matches.groupby("article_id")
        .agg(title=("title", "first"), url=("url", "first"), source=("source", "first"),
             timestamp=("timestamp", "first"), title_match=("title_match", "first"),
             rank=("rank", "max"))
        .reset_index()
    )
    # Every UTC date in the window, oldest first, 0 where nothing matched
    by_day = per_article.groupby(per_article["timestamp"].dt.strftime("%Y-%m-%d")).size()
    window_days = pd.date_range(start.date(), end.date(), freq="D").strftime("%Y-%m-%d")
    daily = [DailyMatchCount(date=d, count=int(by_day.get(d, 0))) for d in window_days]

    def kind(affected: str) -> str:
        if affected in tracked:
            return "ticker"
        if affected in sector_labels:
            return "sector"
        return "region" if affected in region_labels else "other"

    top = per_article.sort_values(
        ["title_match", "rank", "timestamp", "article_id"], ascending=False
    ).head(limit)
    rows_by_article = {aid: g for aid, g in hits.groupby("article_id")}
    articles = [
        ArticleHit(
            id=str(a.article_id),
            title=a.title,
            url=a.url,
            source=a.source,
            timestamp=a.timestamp.to_pydatetime(),
            title_match=bool(a.title_match),
            sentiments=[
                ArticleSentiment(affected=s.affected, kind=kind(s.affected), score=_r(s.score),
                                 confidence=_r(s.confidence))
                for s in rows_by_article.get(a.article_id, hits[:0])
                .sort_values(["confidence", "affected"], ascending=[False, True])
                .itertuples()
            ],
        )
        for a in top.itertuples()
    ]

    return dict(total_matches=len(per_article), tickers=ticker_rows, related=related,
                daily=daily, articles=articles)


def _sector_search(
    sectors: list[str], tracked: dict[str, dict], end: datetime, days: int,
    min_confidence: float, sector_labels: set[str],
) -> dict:
    members = {t: row for t, row in tracked.items() if row.get("sector") in sectors}
    labels = {YF_SECTOR_TO_MODEL.get(s.lower()) for s in sectors}
    model_label = next(iter(labels)) if len(labels) == 1 else None
    if model_label not in sector_labels:
        model_label = None

    # trend_7d needs 14 days even when days=7; everything else uses `days`
    start = end - timedelta(days=days)
    week_ago, fortnight_ago = end - timedelta(days=7), end - timedelta(days=14)
    wanted = sorted(members) + ([model_label] if model_label else [])
    rows = pd.DataFrame(
        db.get_sentiment_rows(wanted, min(start, fortnight_ago), end) if wanted else [],
        columns=_ROW_COLUMNS,
    )
    rows["timestamp"] = _parse_ts(rows["timestamp"])
    total_matches = rows.loc[rows["timestamp"] >= start, "article_id"].nunique()
    rows = rows[rows["confidence"] >= min_confidence]
    in_window = rows[rows["timestamp"] >= start]

    by_ticker = {t: in_window[in_window["affected"] == t] for t in members}
    means = {t: g["score"].mean() if not g.empty else None for t, g in by_ticker.items()}

    sector_rows = []
    for ticker, g in by_ticker.items():
        mine = rows[rows["affected"] == ticker]
        last = mine[mine["timestamp"] >= week_ago]["score"]
        prev = mine[(mine["timestamp"] >= fortnight_ago) & (mine["timestamp"] < week_ago)]["score"]
        others = [m for t, m in means.items() if t != ticker and m is not None]
        mean = means[ticker]
        sector_rows.append(SectorTickerRow(
            ticker=ticker,
            name=members[ticker].get("name") or ticker,
            mean=_r(mean),
            avg_confidence=_r(g["confidence"].mean()) if not g.empty else None,
            article_count=g["article_id"].nunique(),
            trend_7d=_r(last.mean() - prev.mean()) if not last.empty and not prev.empty else None,
            vs_sector=_r(mean - sum(others) / len(others)) if mean is not None and others else None,
            pending=not members[ticker].get("sentiment_ready"),
        ))
    sector_rows.sort(key=lambda r: (-r.article_count, r.ticker))

    label_rows = in_window[in_window["affected"] == model_label] if model_label else in_window[:0]
    summary = SectorSummary(
        sectors=sorted(sectors),
        model_label=model_label,
        article_count=label_rows["article_id"].nunique(),
        mean=_r(label_rows["score"].mean()) if not label_rows.empty else None,
    )
    return dict(total_matches=total_matches, sector=summary,
                sector_rows=sector_rows)


def search_keyword(
    q: str, days: int, min_confidence: float, limit: int = 20
) -> KeywordSearchResponse:
    """Search stored news for q. A q naming a tracked sector gives the sector view
    (match_type "sector"); anything else gives the theme view over articles whose
    title or body matches q. Tickers and company names are resolved in the frontend.
    min_confidence filters the sentiment rows behind every number and each article's
    sentiments list, never which articles match: total_matches, daily and articles
    cover every matching article.
    DB calls: tracked_tickers, then the search RPC (theme only) and one baseline query."""
    q = q.strip()
    tracked = {r["ticker"]: r for r in db.get_all_tracked_tickers(exclude_untracked=True)}
    scraped = _parse_ts(pd.Series([r.get("last_scraped") for r in tracked.values()], dtype=object))
    last = scraped.max() if not scraped.empty else None
    last_updated = None if last is None or pd.isna(last) else last.to_pydatetime()

    sector_labels, region_labels = _model_labels()
    end = datetime.now(tz=timezone.utc)
    tracked_sectors = {r["sector"] for r in tracked.values() if r.get("sector")}
    sectors = _match_sectors(q, tracked_sectors, sector_labels)

    base = dict(query=q, days=days, min_confidence=min_confidence, last_updated=last_updated,
                tickers=[], related=[], daily=[], articles=[], sector=None, sector_rows=[])
    if sectors:
        result = _sector_search(sectors, tracked, end, days, min_confidence, sector_labels)
        return KeywordSearchResponse(**(base | result), match_type="sector")
    result = _theme_search(q, tracked, end - timedelta(days=days), end, min_confidence, limit,
                           sector_labels, region_labels)
    return KeywordSearchResponse(**(base | result), match_type="theme")
