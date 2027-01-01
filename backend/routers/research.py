"""
routers/research.py
GET  /api/research/{ticker}                    — Aggregated deep-dive
GET  /api/research/{ticker}/sentiment-status   — Polling endpoint for new tickers
WS   /api/research/{ticker}/scrape-stream      — Live scrape progress stream
"""

import asyncio
import logging
import queue as stdlib_queue
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

import jwt as pyjwt
from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect

import db.supabase as db
import services.market_service as market_service
import services.pead_service as pead_service
import services.sentiment_service as sentiment_service
from core import ticker_cache, ticker_quota
from core.auth import verify_token
from core.authz import Principal, load_principal, require_permission
from core.config import settings
from db.models import ArticleSummary, SentimentData, SentimentStatus, TickerDeepDive
from workers.scheduler import trigger_ondemand_scrape

log = logging.getLogger(__name__)
router = APIRouter(
    prefix="/api/research",
    tags=["research"],
)


# A ticker as yfinance writes it, upper-cased: AAPL, BRK.B, ^GSPC, EURUSD=X, BTC-USD
SYMBOL_RE = re.compile(r"[A-Z0-9^][A-Z0-9.\-=]{0,14}")


def _symbol(ticker: str) -> str:
    """The upper-cased ticker from the path, or 422 if it can't be a symbol."""
    symbol = ticker.upper()
    if not SYMBOL_RE.fullmatch(symbol):
        raise HTTPException(status_code=422, detail="Not a valid ticker symbol")
    return symbol


def _over_the_cap() -> HTTPException:
    return HTTPException(
        status_code=429,
        detail=(
            f"You can add up to {settings.new_tickers_per_user_per_day} new tickers "
            "a day. Try again tomorrow."
        ),
    )


def _get_or_create_ticker(ticker: str, principal: Principal) -> dict:
    """
    Return the tracked_tickers row. If the ticker is new, insert it and trigger
    the on-demand scrape: that needs tickers.create, and uses one of the
    caller's daily slots (core/ticker_quota.py). When two requests add the same
    ticker at once, only the one whose insert lands starts the scrape.
    """
    tracked = db.get_tracked_ticker(ticker)
    if tracked:
        if not tracked.get("sentiment_ready") and not tracked.get("last_scraped"):
            # The first scrape failed or was interrupted: try again
            # (no-op if one is already running)
            trigger_ondemand_scrape(ticker)
        return tracked

    if not principal.has("tickers.create"):
        raise HTTPException(
            status_code=403,
            detail=f"'{ticker}' isn't tracked yet, and adding tickers needs tickers.create",
        )
    user_id = str(principal.user_id)

    # Over the cap: turn the request away before the yfinance lookup, which would
    # otherwise run again on every retry (the research page retries on errors)
    if not ticker_quota.has_room(user_id):
        raise _over_the_cap()

    # New ticker — get metadata from yfinance (a typo 404s without using a slot)
    info = market_service.get_ticker_info(ticker)
    if not info:
        raise HTTPException(status_code=404, detail=f"Ticker '{ticker}' not found")

    day = ticker_quota.take(user_id)
    if day is None:                 # used up by a parallel request since the check
        raise _over_the_cap()

    name = info.get("longName") or info.get("shortName") or ticker
    sector = info.get("sector") or ""
    region = info.get("financialCurrency") or info.get("region") or ""
    country = info.get("country") or ""
    added_by = principal.email

    try:
        created = db.insert_tracked_ticker(
            ticker=ticker, name=name, sector=sector, region=region, country=country,
            added_by=added_by, added_by_user_id=user_id,
        )
    except Exception:
        ticker_quota.give_back(user_id, day)
        raise

    if not created:
        # Someone added it a moment ago, and their request started the scrape
        ticker_quota.give_back(user_id, day)
        tracked = db.get_tracked_ticker(ticker)
        if not tracked:
            raise HTTPException(status_code=409, detail=f"'{ticker}' changed while being added")
        return tracked

    ticker_cache.add(ticker)

    # Trigger background sentiment scrape (does NOT block this request)
    trigger_ondemand_scrape(ticker)

    return {
        "ticker": ticker,
        "status": "tracking",
        "sentiment_ready": False,
        "added_by": added_by,
        "last_scraped": None,
        "name": name,
        "sector": sector,
    }


@router.get("/{ticker}", response_model=TickerDeepDive, operation_id="getResearch")
def get_research(
    ticker: str, principal: Principal = Depends(require_permission("research.read"))
):
    ticker = _symbol(ticker)

    tracked = _get_or_create_ticker(ticker, principal)

    name = tracked.get("name") or ticker
    sector = tracked.get("sector") or ""
    status = tracked.get("status", "tracking")
    never_scraped = not tracked.get("sentiment_ready") and not tracked.get("last_scraped")
    if status == "tracking" and never_scraped:
        status = "new"

    sentiment_ready = bool(tracked.get("sentiment_ready", False))

    # Always fetch price; fetch sentiment + pre-stored PEAD only when ready
    price_data = None
    sentiment_data = None
    pead_signal = None

    with ThreadPoolExecutor(max_workers=3) as executor:
        futures: dict = {executor.submit(market_service.get_price_data, ticker): "price"}
        if sentiment_ready:
            futures[executor.submit(sentiment_service.get_sentiment_data, ticker)] = "sentiment"
            futures[executor.submit(pead_service.get_pead_signal, ticker)] = "pead"

        for future in as_completed(futures):
            key = futures[future]
            try:
                result = future.result()
                if key == "price":
                    price_data = result
                elif key == "sentiment":
                    sentiment_data = result
                elif key == "pead":
                    pead_signal = result
            except Exception as e:
                log.error(f"Failed fetching {key} for {ticker}: {e}")

    if price_data is None:
        raise HTTPException(status_code=502, detail=f"Could not fetch price data for {ticker}")

    # For new tickers compute PEAD immediately — it doesn't depend on sentiment
    if not sentiment_ready and pead_signal is None:
        try:
            pead_signal = pead_service.compute_pead_signal(ticker)
        except Exception as e:
            log.error(f"PEAD compute failed for new ticker {ticker}: {e}")

    raw_articles = db.get_articles_for_ticker(ticker, limit=20)
    articles = [
        ArticleSummary(
            id=a["id"],
            title=a["title"],
            url=a["url"],
            source=a["source"],
            timestamp=a["timestamp"],
            sentiment=a["sentiment"],
            confidence=a["confidence"],
        )
        for a in raw_articles
    ]

    return TickerDeepDive(
        ticker=ticker,
        name=name,
        sector=sector,
        status=status,
        sentiment_ready=sentiment_ready,
        price=price_data,
        sentiment=sentiment_data,
        pead=pead_signal,
        articles=articles,
    )


@router.get(
    "/{ticker}/sentiment",
    response_model=SentimentData,
    operation_id="getTickerSentiment",
    dependencies=[Depends(require_permission("research.read"))],
)
def get_ticker_sentiment(
    ticker: str,
    min_confidence: float | None = Query(default=None, ge=0.0, le=1.0),
    days: int = Query(default=180, ge=7, le=730),
):
    ticker = _symbol(ticker)
    data = sentiment_service.get_sentiment_data(ticker, days=days, min_confidence=min_confidence)
    if data is None:
        raise HTTPException(status_code=404, detail=f"No sentiment data for '{ticker}'")
    return data


@router.get(
    "/{ticker}/sentiment-status",
    response_model=SentimentStatus,
    operation_id="getSentimentStatus",
    dependencies=[Depends(require_permission("research.read"))],
)
def get_sentiment_status(ticker: str):
    ticker = _symbol(ticker)
    tracked = db.get_tracked_ticker(ticker)
    if not tracked:
        raise HTTPException(status_code=404, detail=f"Ticker '{ticker}' not tracked")

    ready = bool(tracked.get("sentiment_ready", False))
    article_count = db.get_sentiment_article_count(ticker)

    estimated_remaining: int | None = None
    if not ready:
        estimated_remaining = max(0, 100 - article_count * 2)

    return SentimentStatus(
        ready=ready,
        article_count=article_count,
        estimated_seconds_remaining=estimated_remaining if not ready else None,
    )


# ── WebSocket scrape stream ────────────────────────────────────────────────────

# HTTP dependencies (bearer token, require_permission) don't run on
# WebSocket routes (FastAPI skips non-HTTP dependencies on WS endpoints).
# The client authenticates in its first message instead. The token isn't put in
# the URL, because URLs (query string included) end up in access logs.

AUTH_TIMEOUT_SECONDS = 5.0
# 1008 = policy violation: the connection didn't authenticate
WS_POLICY_VIOLATION = 1008


async def _authenticate(websocket: WebSocket) -> dict | None:
    """Wait for {"type": "auth", "token": "<jwt>"} as the first message and
    return the verified claims. On a missing, late, malformed or invalid token,
    send an error event, close with 1008 and return None."""
    try:
        message = await asyncio.wait_for(websocket.receive_json(), AUTH_TIMEOUT_SECONDS)
    except WebSocketDisconnect:
        return None
    except (TimeoutError, ValueError, KeyError, TypeError):
        # Timed out, not JSON, or a binary frame
        message = None

    is_auth = isinstance(message, dict) and message.get("type") == "auth"
    token = message.get("token") if is_auth else None
    detail = "Expected an auth message with a token"
    if isinstance(token, str) and token:
        try:
            return verify_token(token)
        except pyjwt.PyJWTError:
            detail = "Invalid or expired token"

    await websocket.send_json({"stage": "error", "detail": detail})
    await websocket.close(code=WS_POLICY_VIOLATION)
    return None


@router.websocket("/{ticker}/scrape-stream")
async def scrape_stream(websocket: WebSocket, ticker: str):
    """
    Stream scrape-and-inference progress for a newly tracked ticker.

    Client connects to ws://.../api/research/{TICKER}/scrape-stream and sends
    {"type": "auth", "token": "<jwt>"} as its first message, within 5 seconds.

    Events pushed as JSON:
        { stage, article_title, sentiment, articles_done, articles_total }

    stage values:
        "analyzing" — article just processed by FinBERT
        "done"      — pipeline finished; sentiment_ready is now true
        "error"     — auth failure or internal error
    """
    await websocket.accept()
    ticker = ticker.upper()

    claims = await _authenticate(websocket)
    if claims is None:
        return

    try:
        principal = await asyncio.to_thread(load_principal, claims)
    except HTTPException as e:
        await websocket.send_json({"stage": "error", "detail": e.detail})
        await websocket.close(code=4001 if e.status_code == 401 else 1011)
        return
    if not principal.has("research.read"):
        await websocket.send_json({"stage": "error", "detail": "Missing permission: research.read"})
        await websocket.close(code=4003)
        return

    # If ticker is already ready, there's nothing to stream
    tracked = db.get_tracked_ticker(ticker)
    if not tracked or tracked.get("sentiment_ready"):
        await websocket.send_json({
            "stage": "done", "articles_done": 0,
            "article_title": None, "sentiment": None, "articles_total": None,
        })
        await websocket.close()
        return

    # The background scrape is triggered by _get_or_create_ticker (in get_research).
    # It registers a queue in scrape_stream.py just before starting work.
    # We poll for up to 3 seconds to let the thread get started.
    from workers.scrape_stream import get_scrape_queue

    event_queue = None
    for _ in range(30):
        event_queue = get_scrape_queue(ticker)
        if event_queue is not None:
            break
        await asyncio.sleep(0.1)

    if event_queue is None:
        # Scrape hasn't started or already finished — send done and exit
        await websocket.send_json({
            "stage": "done", "articles_done": 0,
            "article_title": None, "sentiment": None, "articles_total": None,
        })
        await websocket.close()
        return

    loop = asyncio.get_event_loop()

    try:
        while True:
            try:
                # Block in an executor thread so the event loop stays free
                event = await loop.run_in_executor(
                    None, lambda: event_queue.get(timeout=120)
                )
            except stdlib_queue.Empty:
                log.warning(f"scrape-stream timed out for {ticker}")
                break

            await websocket.send_json({
                "stage": event.stage,
                "article_title": event.article_title,
                "sentiment": event.sentiment,
                "articles_done": event.articles_done,
                "articles_total": event.articles_total,
            })

            if event.stage in ("done", "error"):
                break

    except WebSocketDisconnect:
        log.info(f"scrape-stream client disconnected for {ticker}")
    finally:
        try:
            await websocket.close()
        except RuntimeError:
            pass
