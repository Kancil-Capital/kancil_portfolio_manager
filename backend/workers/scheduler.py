"""
workers/scheduler.py
APScheduler job definitions.
BackgroundScheduler runs in a daemon thread alongside FastAPI.
Start/stop is handled via FastAPI lifespan in main.py.
"""

import logging

from apscheduler.schedulers.background import BackgroundScheduler

from screener.refresh import run_scheduled_refresh
from workers.sentiment_pipeline import run_daily_sentiment_pipeline

log = logging.getLogger(__name__)

scheduler = BackgroundScheduler(timezone="UTC")

# Daily sentiment pipeline — 22:00 UTC, after the US close (21:00 UTC in winter,
# 20:00 UTC in summer), so each run includes that day's session news
scheduler.add_job(
    func=run_daily_sentiment_pipeline,
    trigger="cron",
    hour=22,
    minute=0,
    id="daily_sentiment",
    replace_existing=True,
    misfire_grace_time=600,  # 10 minutes
)

# Screener: re-scrape statements of companies that have reported — 06:00 UTC
scheduler.add_job(
    func=run_scheduled_refresh,
    trigger="cron",
    hour=6,
    minute=0,
    id="screener_earnings_refresh",
    replace_existing=True,
    misfire_grace_time=3600,
)


def start_scheduler() -> None:
    if not scheduler.running:
        scheduler.start()
        log.info("APScheduler started (daily_sentiment @ 22:00 UTC, "
                 "screener_earnings_refresh @ 06:00 UTC)")


def stop_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
        log.info("APScheduler stopped")


def trigger_ondemand_scrape(ticker: str) -> bool:
    """
    Immediately dispatch an on-demand scrape for a ticker in a background thread
    (non-blocking). Returns False, and does nothing, if one is already running.
    """
    import threading

    from workers.scrape_stream import try_register_scrape
    from workers.sentiment_pipeline import run_ondemand_ticker_scrape

    # Register before the thread starts so the WebSocket endpoint finds the queue
    event_queue = try_register_scrape(ticker)
    if event_queue is None:
        log.info(f"On-demand scrape already running for {ticker}")
        return False

    thread = threading.Thread(
        target=run_ondemand_ticker_scrape,
        args=(ticker,),
        kwargs={"event_queue": event_queue},
        name=f"ondemand-scrape-{ticker}",
        daemon=True,
    )
    thread.start()
    log.info(f"On-demand scrape dispatched for {ticker}")
    return True
