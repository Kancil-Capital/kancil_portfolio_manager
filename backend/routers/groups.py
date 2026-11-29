"""
routers/groups.py
GET    /api/groups/{group_id}/tickers            — the group's watchlist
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
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status

import db.supabase as db
from core.auth import get_bearer_token
from core.authz import Principal, require_group_permission
from db.models import AddGroupTickerRequest, GroupTicker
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
    if not db.remove_group_ticker(str(group_id), symbol):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{symbol} is not on this group's list")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
