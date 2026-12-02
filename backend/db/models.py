"""
db/models.py
All Pydantic response models for the Kancil Portfolio Manager API.
"""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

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
    # Each ticker's own score, when the article was merged across tickers
    sentiment_by_ticker: dict[str, float] | None = None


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
    # Whether the caller may change this ticker's status or delete it
    can_manage: bool = False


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


class GroupRef(BaseModel):
    """A team's id, short name and name: enough to open its page."""
    id: UUID
    slug: str
    name: str


class AddGroupTickerRequest(BaseModel):
    ticker: str


class TickerSnapshot(BaseModel):
    """Shared market data for one ticker, as the group dashboard shows it."""
    price: float | None
    change_pct: float | None          # 1-day change, as a fraction (0.0184 = +1.84%)
    sentiment_7d: float | None        # mean FinBERT score over the last 7 days
    next_earnings: str | None         # ISO date
    days_to_earnings: int | None


class GroupDashboardTicker(GroupTicker):
    snapshot: TickerSnapshot


class GroupDashboard(BaseModel):
    tickers: list[GroupDashboardTicker]
    news: list[ArticleWithTickers]    # latest headlines across the group's tickers


# ── Fund overview ──────────────────────────────────────────────────────────────

class OverviewMember(BaseModel):
    user_id: UUID
    email: str | None
    role: Literal["pm", "analyst"]


class OverviewTeam(BaseModel):
    id: UUID
    slug: str
    name: str
    members: list[OverviewMember]   # Lead Analysts first
    tracked: int
    added_this_week: int
    last_activity: str | None       # when a ticker was last added to the list


class OverviewTicker(BaseModel):
    ticker: str
    name: str
    teams: list[str]                # team slugs, by name
    snapshot: TickerSnapshot


class Overview(BaseModel):
    teams: list[OverviewTeam]
    tickers: list[OverviewTicker]   # most-shared first


# ── Admin console ──────────────────────────────────────────────────────────────

class AdminUserGroup(BaseModel):
    id: UUID
    slug: str
    name: str
    role: Literal["pm", "analyst"]


class AdminUser(BaseModel):
    user_id: UUID
    email: str | None
    role: Literal["admin", "member", "readonly"]
    disabled: bool
    invited: bool                   # hasn't accepted the invite yet
    created_at: str | None
    last_sign_in_at: str | None
    groups: list[AdminUserGroup]


class InviteUserRequest(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    # Analyst by default (decided 29 Nov): the member role, plus the team if given
    role: Literal["member", "readonly"] = "member"
    group_id: UUID | None = None

    @field_validator("email", mode="before")
    @classmethod
    def _normalise_email(cls, v):
        return v.strip().lower() if isinstance(v, str) else v


class InvitedUser(BaseModel):
    user_id: UUID


class SetRoleRequest(BaseModel):
    role: Literal["member", "readonly"]


class AdminGroup(BaseModel):
    id: UUID
    slug: str
    name: str
    members: list[OverviewMember]


class CreateGroupRequest(BaseModel):
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")
    name: str = Field(min_length=1, max_length=80)


class RenameGroupRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class SetMemberRequest(BaseModel):
    role: Literal["pm", "analyst"]


class AuditEntry(BaseModel):
    id: int
    at: str
    action: str
    actor_email: str | None
    db_user: str | None
    target_email: str | None
    group_name: str | None
    before: dict | None
    after: dict | None
