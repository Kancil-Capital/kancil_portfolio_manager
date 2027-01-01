import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import db.supabase as db
from core import ticker_cache
from core.config import settings
from routers import (
    admin,
    calendar,
    groups,
    me,
    news,
    overview,
    research,
    screener,
    sentiment_search,
    tickers,
    valuation,
)
from workers.scheduler import start_scheduler, stop_scheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
# httpx logs every request URL at INFO, and Alpha Vantage takes the API key as a
# query parameter, so those lines would contain the key. Only let warnings through.
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── Startup ────────────────────────────────────────────────────────────────
    log.info("Starting Kancil Portfolio Manager API")
    if settings.invite_links_would_point_at_localhost:
        log.warning(
            "APP_URL is not set: invites are refused until it is, because their links "
            "would point at %s", settings.app_url,
        )

    from core.sentiment import get_phrase_matcher, get_sentiment_analyzer, get_spacy_nlp
    from services.pead_service import get_models
    log.info("Loading models...")
    get_models()
    get_spacy_nlp()
    get_phrase_matcher()
    analyzer = get_sentiment_analyzer()
    analyzer.analyze_batch(["Warmup inference pass."] * 8)
    log.info("Models loaded")

    rows = db.get_all_tracked_tickers(exclude_untracked=False)
    ticker_cache.load([r["ticker"] for r in rows])

    start_scheduler()

    yield

    # ── Shutdown ───────────────────────────────────────────────────────────────
    log.info("Shutting down")
    stop_scheduler()


app = FastAPI(
    title="Kancil Portfolio Manager API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routers ────────────────────────────────────────────────────────────────────
app.include_router(research.router)
app.include_router(calendar.router)
app.include_router(news.router)
app.include_router(tickers.router)
app.include_router(sentiment_search.router)
app.include_router(me.router)
app.include_router(groups.router)
app.include_router(overview.router)
app.include_router(admin.router)
app.include_router(screener.router)
app.include_router(valuation.router)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "version": "0.1.0"}
