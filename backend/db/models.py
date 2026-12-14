"""
db/models.py
All Pydantic response models for the Kancil Portfolio Manager API.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

# ── Price ──────────────────────────────────────────────────────────────────────

class OHLCVPoint(BaseModel):
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: int


class Technicals(BaseModel):
    rsi_14: float
    ma20: float
    ma50: float
    pct_above_ma20: float
    pct_above_ma50: float
    atr_pct: float


class PriceData(BaseModel):
    current: float
    change_pct: float
    ohlcv: list[OHLCVPoint]
    technicals: Technicals


# ── Sentiment ──────────────────────────────────────────────────────────────────

class SentimentDaily(BaseModel):
    date: str
    mean: float
    positive: int
    neutral: int
    negative: int
    count: int


class LagCorrelation(BaseModel):
    lag: int = Field(description="Trading days from the sentiment to the return it is paired with")
    correlation: float = Field(description="Pearson r of daily mean sentiment[t] and return[t+lag]")
    n: int = Field(description="Number of (sentiment, return) pairs behind the correlation")
    p_value: float = Field(
        description="Two-sided p-value, Bonferroni-adjusted for the number of lags tested"
    )
    significant: bool = Field(
        description="Adjusted p-value is below the backend's significance level"
    )


class SentimentStats(BaseModel):
    mean_30d: float
    median_30d: float
    net_sentiment: float
    total_articles: int
    positive_count: int
    neutral_count: int
    negative_count: int
    sentiment_ratio: float   # positive / total
    # Strongest lag among the significant ones; null when none is significant
    best_lag: int | None
    best_lag_correlation: float | None


class KeywordCount(BaseModel):
    word: str
    count: int


class ScatterPoint(BaseModel):
    sentiment: float
    next_day_return: float


class SentimentData(BaseModel):
    daily: list[SentimentDaily]
    lag_correlations: list[LagCorrelation]
    stats: SentimentStats
    keywords: list[KeywordCount]
    scores: list[float]
    scatter_points: list[ScatterPoint]


# ── PEAD ───────────────────────────────────────────────────────────────────────

class PeadFeatures(BaseModel):
    ret_5d_pre: float | None = None
    ret_10d_pre: float | None = None
    ret_20d_pre: float | None = None
    pre_earn_vol_20d: float | None = None
    volume_ratio: float | None = None
    sue: float | None = None
    eps_surprise: float | None = None
    hist_beat_rate: float | None = None
    beat_streak: int | None = None
    rate_regime: int | None = None
    vix_regime: int | None = None
    tnx: float | None = None
    vix: float | None = None


class EarningsHistoryItem(BaseModel):
    date: str
    eps_surprise: float | None
    sue: float | None
    beat: bool


class PeadSignal(BaseModel):
    earnings_date: str
    days_to_earnings: int
    outperform_prob_5d: float
    outperform_prob_10d: float
    outperform_prob_20d: float
    best_horizon: int
    features: PeadFeatures
    earnings_history: list[EarningsHistoryItem]


# ── Articles ───────────────────────────────────────────────────────────────────

class ArticleSummary(BaseModel):
    id: str
    title: str
    url: str
    source: str
    timestamp: str
    sentiment: float
    confidence: float


class ArticleWithTickers(BaseModel):
    id: str
    title: str
    url: str
    source: str
    timestamp: str
    sentiment: float
    confidence: float
    tickers: list[str]
    affected: str | None = None


# ── Research deep-dive ─────────────────────────────────────────────────────────

class TickerDeepDive(BaseModel):
    ticker: str
    name: str
    sector: str
    status: str                     # "new" | "tracking" | "held" | "untracked"
    sentiment_ready: bool
    price: PriceData
    sentiment: SentimentData | None
    pead: PeadSignal | None
    articles: list[ArticleSummary]


class SentimentStatus(BaseModel):
    ready: bool
    article_count: int
    estimated_seconds_remaining: int | None


# ── Calendar ───────────────────────────────────────────────────────────────────

class CalendarEvent(BaseModel):
    ticker: str
    name: str
    sector: str
    status: str
    earnings_date: str
    days_to_earnings: int
    sentiment_score: float | None
    sue: float | None
    outperform_prob: float | None
    hist_beat_rate: float | None
    ret_5d_pre: float | None


class CalendarResponse(BaseModel):
    events: list[CalendarEvent]


# ── News ───────────────────────────────────────────────────────────────────────

class NewsResponse(BaseModel):
    articles: list[ArticleWithTickers]
    total: int


# ── Tickers ────────────────────────────────────────────────────────────────────

class TrackedTicker(BaseModel):
    ticker: str
    name: str
    added_at: str
    added_by: str | None
    status: str
    last_scraped: str | None
    sentiment_ready: bool


class EpsRecord(BaseModel):
    ticker: str
    fiscal_date: str
    earnings_date: str | None
    reported_eps: float | None
    estimated_eps: float | None
    eps_surprise: float | None
    eps_surprise_pct: float | None
    sue: float | None
    fetched_at: str


# ── Me ─────────────────────────────────────────────────────────────────────────

class MeGroup(BaseModel):
    id: UUID
    slug: str
    name: str
    role: Literal["pm", "analyst"]
    permissions: list[str]


class Me(BaseModel):
    user_id: UUID
    email: str | None
    role: Literal["admin", "member", "readonly"]
    groups: list[MeGroup]
    permissions: list[str]  # global permissions only; group ones are on each group


# ── Group watchlists ───────────────────────────────────────────────────────────

class GroupTicker(BaseModel):
    ticker: str
    name: str
    added_by: str | None
    added_by_user_id: UUID | None
    added_at: str
    sentiment_ready: bool


class AddGroupTickerRequest(BaseModel):
    ticker: str


# ── Keyword search ─────────────────────────────────────────────────────────────

class ThemeTickerRow(BaseModel):
    ticker: str
    name: str
    match_count: int = Field(description="Matching articles that name this ticker")
    mean_in_matches: float = Field(
        description="Mean sentiment for this ticker in matching articles"
    )
    mean_in_other_news: float | None = Field(
        description="Mean sentiment for this ticker in its other articles in the window; "
                    "null when it has none"
    )
    other_news_count: int
    gap: float | None = Field(
        description="mean_in_matches - mean_in_other_news. Descriptive, not a price signal"
    )
    avg_confidence: float = Field(description="Mean confidence of the matching rows")
    pending: bool = Field(
        description="Ticker's first scrape hasn't finished (sentiment_ready false)"
    )


class RelatedEntity(BaseModel):
    name: str = Field(description="Model sector or region label, e.g. Technology, China")
    kind: Literal["sector", "region"]
    match_count: int
    mean: float


class DailyMatchCount(BaseModel):
    date: str = Field(description="UTC date, YYYY-MM-DD")
    count: int = Field(description="Distinct matching articles published that day")


class ArticleSentiment(BaseModel):
    affected: str
    kind: Literal["ticker", "sector", "region", "other"] = Field(
        description="ticker: a tracked ticker; sector/region: a model label; "
                    "other: anything else, including untracked tickers"
    )
    score: float
    confidence: float


class ArticleHit(BaseModel):
    id: str
    title: str
    url: str
    source: str
    timestamp: datetime
    title_match: bool = Field(description="The query matches the title, not only the body")
    sentiments: list[ArticleSentiment]


class SectorSummary(BaseModel):
    sectors: list[str] = Field(description="The yfinance sectors searched (tracked_tickers.sector)")
    model_label: str | None = Field(
        description="The sentiment model's label for this sector; null when it has none"
    )
    article_count: int = Field(description="Articles the model tagged with model_label")
    mean: float | None


class SectorTickerRow(BaseModel):
    ticker: str
    name: str
    mean: float | None
    avg_confidence: float | None
    article_count: int
    trend_7d: float | None = Field(
        description="Mean of the last 7 days minus mean of the 7 days before; "
                    "null if either is empty"
    )
    vs_sector: float | None = Field(
        description="This ticker's mean minus the mean of the sector's other tickers with data"
    )
    pending: bool


class KeywordSearchResponse(BaseModel):
    query: str
    match_type: Literal["theme", "sector"]
    days: int
    min_confidence: float
    last_updated: datetime | None = Field(
        description="Most recent scrape of any tracked ticker (max last_scraped)"
    )
    total_matches: int = Field(
        description="Distinct matching articles in the window, whatever their confidence. "
                    "Sector view: articles naming the sector's tickers or its model label"
    )
    tickers: list[ThemeTickerRow]
    related: list[RelatedEntity]
    daily: list[DailyMatchCount]
    articles: list[ArticleHit]
    sector: SectorSummary | None
    sector_rows: list[SectorTickerRow]
