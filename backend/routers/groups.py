"""
routers/groups.py
GET    /api/groups                               — every team's id and name (groups.read_all)
GET    /api/groups/{group_id}/tickers            — the group's watchlist
GET    /api/groups/{group_id}/dashboard          — the watchlist with market data and news
POST   /api/groups/{group_id}/tickers            — add a ticker (tracks it first if new)
DELETE /api/groups/{group_id}/tickers/{ticker}   — remove it from this group only

Reading needs group.read: the group's members, plus groups.read_all, which gives
admins a read-only view of every group. Changing the list needs
group.watchlist.edit, which PMs and analysts both have.

Reads run as the user (db.user_client), so RLS checks access again. Writes use
the service client after the permission check; clients can't write the table.
For groups.read_all, an unknown group id is just an empty list.
"""

import logging
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from postgrest.exceptions import APIError

import db.supabase as db
import services.market_service as market_service
import services.sentiment_service as sentiment_service
from core.auth import get_bearer_token
from core.authz import Principal, require_group_permission, require_permission
from db.models import (
    AddGroupTickerRequest,
    ArticleWithTickers,
    GroupDashboard,
    GroupDashboardTicker,
    GroupRef,
    GroupTicker,
    TickerSnapshot,
)
from routers.research import _get_or_create_ticker

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/groups", tags=["groups"])

# Same shape as the symbols we already track (e.g. NVDA, BRK.B, ^GSPC, EURUSD=X)
SYMBOL_RE = re.compile(r"^[A-Z0-9^][A-Z0-9.\-=]{0,14}$")


def _to_model(row: dict, tracked: dict | None = None) -> GroupTicker:
    tracked = tracked if tracked is not None else (row.get("tracked_tickers") or {})
    return GroupTicker(
        ticker=row["ticker"],
        name=tracked.get("name") or row["ticker"],
        added_by=row.get("added_by"),
        added_by_user_id=row.get("added_by_user_id"),
        added_at=str(row.get("added_at") or ""),
        sentiment_ready=bool(tracked.get("sentiment_ready", False)),
    )


def _symbol(raw: str) -> str:
    symbol = raw.strip().upper()
    if not SYMBOL_RE.match(symbol):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"Not a valid ticker symbol: {raw!r}"
        )
    return symbol


@router.get("", response_model=list[GroupRef], operation_id="listGroups")
def list_groups(_: Principal = Depends(require_permission("groups.read_all"))) -> list[GroupRef]:
    """Every team, without its members or market data, so a page can turn a team's
    short name into its id (read-only View-as) without loading the fund overview."""
    return [GroupRef(id=g["id"], slug=g["slug"], name=g["name"]) for g in db.list_groups()]


@router.get(
    "/{group_id}/tickers", response_model=list[GroupTicker], operation_id="listGroupTickers"
)
def list_group_tickers(
    group_id: UUID,
    _: Principal = Depends(require_group_permission("group.read")),
    token: str = Depends(get_bearer_token),
) -> list[GroupTicker]:
    return [_to_model(r) for r in db.list_group_tickers(token, str(group_id))]


# ── Dashboard ──────────────────────────────────────────────────────────────────
# Market data is shared, so snapshots are cached per ticker (not per group) for
# SNAPSHOT_TTL_SECONDS, in this process's memory like the other caches. Only
# yfinance and the sentiment table are read: no PEAD/EPS, so no Alpha Vantage
# calls on page load.

SNAPSHOT_TTL_SECONDS = 15 * 60
NEWS_PER_TICKER = 5
# A month, because a week of daily bars is often under the 5 rows
# get_raw_price_df needs (holidays, recent listings) and then returns None
PRICE_PERIOD = "1mo"

_snapshots: dict[str, tuple[float, TickerSnapshot]] = {}
_snapshots_lock = threading.Lock()


def _finite(value) -> float | None:
    """A float, or None for None, NaN and infinity (which JSON can't carry)."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _build_snapshot(ticker: str) -> TickerSnapshot:
    price = change = sentiment = None
    next_earnings = days_to = None
    try:
        df = market_service.get_raw_price_df(ticker, period=PRICE_PERIOD)
        if df is not None:
            closes = df["close"].dropna()
            closes = closes[closes.map(math.isfinite)]
            if len(closes):
                price = float(closes.iloc[-1])
                if len(closes) >= 2 and float(closes.iloc[-2]):
                    change = price / float(closes.iloc[-2]) - 1
    except Exception:
        log.warning("Price lookup failed for %s", ticker, exc_info=True)
    try:
        sentiment = _finite(sentiment_service.get_latest_sentiment_score(ticker, days=7))
    except Exception:
        log.warning("Sentiment lookup failed for %s", ticker, exc_info=True)
    try:
        events = market_service.get_upcoming_earnings([ticker], days_ahead=180)
        if events:
            next_earnings, days_to = events[0]["earnings_date"], events[0]["days_to_earnings"]
    except Exception:
        log.warning("Earnings lookup failed for %s", ticker, exc_info=True)
    return TickerSnapshot(
        price=round(price, 4) if price is not None else None,
        change_pct=round(_finite(change), 6) if _finite(change) is not None else None,
        sentiment_7d=sentiment,
        next_earnings=next_earnings,
        days_to_earnings=days_to,
    )


def get_snapshot(ticker: str) -> TickerSnapshot:
    now = time.monotonic()
    with _snapshots_lock:
        hit = _snapshots.get(ticker)
        if hit and hit[0] > now:
            return hit[1]
    snap = _build_snapshot(ticker)
    # The market-data helpers swallow their own errors and return None or [], so
    # "the lookup worked" can only mean the price came back. A snapshot without
    # one is returned but not cached, so the next load tries again. (A missing
    # earnings date can't be told apart from a failed lookup, so it is cached.)
    if snap.price is not None:
        with _snapshots_lock:
            _snapshots[ticker] = (time.monotonic() + SNAPSHOT_TTL_SECONDS, snap)
    return snap


def clear_snapshot_cache() -> None:
    with _snapshots_lock:
        _snapshots.clear()


def merge_news(rows_by_ticker: dict[str, list[dict]]) -> list[ArticleWithTickers]:
    """One entry per article, newest first. get_articles_paginated(ticker=...)
    returns each article tagged with only the ticker asked for, and that
    ticker's score, so an article found under several tickers is merged: its
    tickers are combined, its sentiment is their mean, and each ticker's own
    score is kept in sentiment_by_ticker for when one ticker is selected."""
    merged: dict[str, dict] = {}
    for ticker, rows in rows_by_ticker.items():
        for row in rows:
            entry = merged.setdefault(row["id"], {"row": row, "tickers": set(), "scores": {}})
            entry["tickers"].update(row.get("tickers") or [ticker])
            entry["tickers"].add(ticker)
            score = _finite(row["sentiment"])
            if score is not None:
                entry["scores"][ticker] = round(score, 4)
    articles = []
    for entry in merged.values():
        r = entry["row"]
        scores = list(entry["scores"].values())
        articles.append(ArticleWithTickers(
            id=r["id"], title=r["title"], url=r["url"], source=r["source"],
            timestamp=str(r["timestamp"]),
            sentiment=round(sum(scores) / len(scores), 4) if scores else 0.0,
            sentiment_by_ticker=entry["scores"],
            confidence=round(_finite(r["confidence"]) or 0.0, 4),
            tickers=sorted(entry["tickers"]),
            affected=r.get("affected") if len(entry["tickers"]) == 1 else None,
        ))
    return sorted(articles, key=lambda a: a.timestamp, reverse=True)


def _latest_news(tickers: list[str]) -> list[ArticleWithTickers]:
    """The newest few articles of every ticker, so selecting a quiet ticker on
    the page still finds its news. The page shows the newest overall."""
    rows_by_ticker: dict[str, list[dict]] = {}
    for ticker in tickers:
        try:
            rows_by_ticker[ticker], _ = db.get_articles_paginated(
                ticker=ticker, limit=NEWS_PER_TICKER)
        except Exception:
            log.warning("News lookup failed for %s", ticker, exc_info=True)
    return merge_news(rows_by_ticker)


@router.get(
    "/{group_id}/dashboard", response_model=GroupDashboard, operation_id="getGroupDashboard"
)
def get_group_dashboard(
    group_id: UUID,
    _: Principal = Depends(require_group_permission("group.read")),
    token: str = Depends(get_bearer_token),
) -> GroupDashboard:
    rows = db.list_group_tickers(token, str(group_id))  # as the user: RLS applies
    tickers = [r["ticker"] for r in rows]
    with ThreadPoolExecutor(max_workers=8) as pool:
        snapshots = dict(zip(tickers, pool.map(get_snapshot, tickers)))
    return GroupDashboard(
        tickers=[
            GroupDashboardTicker(**_to_model(r).model_dump(), snapshot=snapshots[r["ticker"]])
            for r in rows
        ],
        news=_latest_news(tickers),
    )


@router.post(
    "/{group_id}/tickers",
    response_model=GroupTicker,
    status_code=status.HTTP_201_CREATED,
    operation_id="addGroupTicker",
)
def add_group_ticker(
    group_id: UUID,
    body: AddGroupTickerRequest,
    principal: Principal = Depends(require_group_permission("group.watchlist.edit")),
) -> GroupTicker:
    symbol = _symbol(body.ticker)

    tracked = db.get_tracked_ticker(symbol)
    if tracked is None:
        # A symbol nobody tracks yet: start tracking it once, firm-wide, the same
        # way the research page does (one data pull, however many groups add it)
        if not principal.has("tickers.create"):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"{symbol} isn't tracked yet, and you can't start tracking new tickers",
            )
        tracked = _get_or_create_ticker(symbol, added_by=principal.email)

    row = db.add_group_ticker(str(group_id), symbol, str(principal.user_id), principal.email)
    if row is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{symbol} is already on this group's list")
    return _to_model(row, tracked)


@router.delete(
    "/{group_id}/tickers/{ticker}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="removeGroupTicker",
)
def remove_group_ticker(
    group_id: UUID,
    ticker: str,
    _: Principal = Depends(require_group_permission("group.watchlist.edit")),
) -> Response:
    symbol = _symbol(ticker)
    removed = db.remove_group_ticker(str(group_id), symbol)
    if removed is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{symbol} is not on this group's list")
    _remember_removed(str(group_id), symbol, removed)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── Undo ───────────────────────────────────────────────────────────────────────
# The row a remove deleted is kept for UNDO_TTL_SECONDS, so Undo can put it back
# with its original "added by" and date. Kept on the server, in this process's
# memory like the other caches, so a client can't claim someone else added a
# ticker. Lost on a restart, which only means Undo answers 404.

UNDO_TTL_SECONDS = 10 * 60

_removed: dict[tuple[str, str], tuple[float, dict]] = {}
_removed_lock = threading.Lock()


def _remember_removed(group_id: str, symbol: str, row: dict) -> None:
    now = time.monotonic()
    with _removed_lock:
        for key in [k for k, (expires, _) in _removed.items() if expires <= now]:
            del _removed[key]
        _removed[(group_id, symbol)] = (now + UNDO_TTL_SECONDS, row)


def _forget_removed(key: tuple[str, str]) -> None:
    with _removed_lock:
        _removed.pop(key, None)


def clear_removed() -> None:
    with _removed_lock:
        _removed.clear()


@router.post(
    "/{group_id}/tickers/{ticker}/restore",
    response_model=GroupTicker,
    status_code=status.HTTP_201_CREATED,
    operation_id="restoreGroupTicker",
)
def restore_group_ticker(
    group_id: UUID,
    ticker: str,
    _: Principal = Depends(require_group_permission("group.watchlist.edit")),
) -> GroupTicker:
    """Undo a remove: put the ticker back as it was, if it was removed in the last
    few minutes and nobody has added it again."""
    symbol = _symbol(ticker)
    key = (str(group_id), symbol)
    with _removed_lock:
        hit = _removed.get(key)
        if hit and hit[0] <= time.monotonic():
            hit = None
    if hit is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Nothing to undo for {symbol}")
    try:
        row = db.restore_group_ticker(str(group_id), hit[1])
    except APIError as e:
        if e.code != "23503":
            raise  # keep the entry so Undo can be retried
        # The ticker or the person who added it was deleted since: can't come back
        _forget_removed(key)
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{symbol} can't be restored any more")
    _forget_removed(key)
    if row is None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{symbol} is already on this group's list")
    return _to_model(row, db.get_tracked_ticker(symbol))
