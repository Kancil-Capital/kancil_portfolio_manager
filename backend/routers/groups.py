"""
routers/groups.py
GET    /api/groups/{group_id}/tickers            — the group's watchlist
GET    /api/groups/{group_id}/dashboard          — the watchlist with market data and news
POST   /api/groups/{group_id}/tickers            — add a ticker (tracks it first if new)
DELETE /api/groups/{group_id}/tickers/{ticker}   — remove it from this group only

Reading needs group.read: the group's members, plus groups.read_all, which gives
the CIO a read-only view of every group. Changing the list needs
group.watchlist.edit, which PMs and analysts both have.

Reads run as the user (db.user_client), so RLS checks access again. Writes use
the service client after the permission check; clients can't write the table.
For groups.read_all, an unknown group id is just an empty list.
"""

import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status

import db.supabase as db
import services.market_service as market_service
import services.sentiment_service as sentiment_service
from core.auth import get_bearer_token
from core.authz import Principal, require_group_permission
from db.models import (
    AddGroupTickerRequest,
    ArticleWithTickers,
    GroupDashboard,
    GroupDashboardTicker,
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
NEWS_LIMIT = 12

_snapshots: dict[str, tuple[float, TickerSnapshot]] = {}
_snapshots_lock = threading.Lock()


def _build_snapshot(ticker: str) -> TickerSnapshot:
    price = change = sentiment = None
    next_earnings = days_to = None
    try:
        df = market_service.get_raw_price_df(ticker, period="5d")
        if df is not None and len(df):
            price = float(df["close"].iloc[-1])
            if len(df) >= 2 and float(df["close"].iloc[-2]):
                change = price / float(df["close"].iloc[-2]) - 1
    except Exception:
        log.warning("Price lookup failed for %s", ticker, exc_info=True)
    try:
        sentiment = sentiment_service.get_latest_sentiment_score(ticker, days=7)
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
        change_pct=round(change, 6) if change is not None else None,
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
    with _snapshots_lock:
        _snapshots[ticker] = (time.monotonic() + SNAPSHOT_TTL_SECONDS, snap)
    return snap


def clear_snapshot_cache() -> None:
    with _snapshots_lock:
        _snapshots.clear()


def _latest_news(tickers: list[str]) -> list[ArticleWithTickers]:
    seen: dict[str, dict] = {}
    for ticker in tickers:
        try:
            rows, _ = db.get_articles_paginated(ticker=ticker, limit=NEWS_PER_TICKER)
        except Exception:
            log.warning("News lookup failed for %s", ticker, exc_info=True)
            continue
        for row in rows:
            seen.setdefault(row["id"], row)
    rows = sorted(seen.values(), key=lambda r: str(r["timestamp"]), reverse=True)[:NEWS_LIMIT]
    return [
        ArticleWithTickers(
            id=r["id"], title=r["title"], url=r["url"], source=r["source"],
            timestamp=str(r["timestamp"]), sentiment=round(float(r["sentiment"]), 4),
            confidence=round(float(r["confidence"]), 4), tickers=r.get("tickers", []),
            affected=r.get("affected"),
        )
        for r in rows
    ]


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
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing permission: tickers.create")
        # Same rules as the research page: tickers.create, the daily cap, owner by id
        tracked = _get_or_create_ticker(symbol, principal)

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
    if not db.remove_group_ticker(str(group_id), symbol):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{symbol} is not on this group's list")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
