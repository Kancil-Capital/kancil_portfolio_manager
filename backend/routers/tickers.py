"""
routers/tickers.py
GET    /api/tickers/symbols      — every tracked symbol (research.read)
GET    /api/tickers              — list all tracked tickers (research.read)
PATCH  /api/tickers/{ticker}     — update status (owner or tickers.manage_any)
DELETE /api/tickers/{ticker}     — delete (owner or tickers.manage_any)
"""

import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

import db.supabase as db
from core import ticker_cache
from core.authz import Principal, get_principal, require_permission
from db.models import TrackedTicker

log = logging.getLogger(__name__)
router = APIRouter(
    prefix="/api/tickers",
    tags=["tickers"],
    dependencies=[Depends(require_permission("research.read"))],
)


class UpdateTickerRequest(BaseModel):
    status: Literal["held", "tracking", "untracked"]


def _can_manage(row: dict, principal: Principal) -> bool:
    """Who may change a ticker's status or delete it: anyone with
    tickers.manage_any, or the user who added it (by user id, not email) while
    they can still add tickers, so a person demoted to Viewer loses it."""
    if principal.has("tickers.manage_any"):
        return True
    owner = row.get("added_by_user_id")
    return (
        owner is not None
        and str(owner) == str(principal.user_id)
        and principal.has("tickers.create")
    )


def _row_to_ticker(row: dict, principal: Principal) -> TrackedTicker:
    return TrackedTicker(
        ticker=row["ticker"],
        name=row.get("name") or row["ticker"],
        added_at=row.get("added_at") or "",
        added_by=row.get("added_by"),
        status=row.get("status", "tracking"),
        last_scraped=row.get("last_scraped"),
        sentiment_ready=bool(row.get("sentiment_ready", False)),
        can_manage=_can_manage(row, principal),
    )


def _existing(ticker: str) -> dict:
    row = db.get_tracked_ticker(ticker)
    if not row:
        raise HTTPException(status_code=404, detail=f"Ticker '{ticker}' not tracked")
    return row


@router.get("/symbols", response_model=list[str], operation_id="getTrackedSymbols")
def get_tracked_symbols():
    return ticker_cache.get_all()


@router.get("", response_model=list[TrackedTicker], operation_id="listTickers")
def list_tickers(principal: Principal = Depends(get_principal)):
    rows = db.get_all_tracked_tickers(exclude_untracked=False)
    return [_row_to_ticker(row, principal) for row in rows]


def _existing_symbol(ticker: str) -> str:
    """The path symbol for a change to a row that already exists. Not checked
    against the new-symbol format: a row saved before that check must still be
    changeable and removable, and an unknown symbol is 404 anyway."""
    return ticker.strip().upper()


@router.patch("/{ticker}", response_model=TrackedTicker, operation_id="updateTickerStatus")
def update_ticker_status(
    ticker: str, body: UpdateTickerRequest, principal: Principal = Depends(get_principal)
):
    ticker = _existing_symbol(ticker)
    if not _can_manage(_existing(ticker), principal):
        raise HTTPException(
            status_code=403,
            detail="You can only change the status of tickers you added",
        )

    db.update_tracked_ticker(ticker, status=body.status)

    row = db.get_tracked_ticker(ticker)
    if not row:  # deleted by someone else between the update and now
        raise HTTPException(status_code=404, detail=f"Ticker '{ticker}' not tracked")
    return _row_to_ticker(row, principal)


@router.delete("/{ticker}", status_code=204, operation_id="deleteTicker")
def delete_ticker(ticker: str, principal: Principal = Depends(get_principal)):
    ticker = _existing_symbol(ticker)
    if not _can_manage(_existing(ticker), principal):
        raise HTTPException(status_code=403, detail="You can only delete tickers you added")

    db.delete_tracked_ticker(ticker)
    ticker_cache.remove(ticker)
    return Response(status_code=204)
