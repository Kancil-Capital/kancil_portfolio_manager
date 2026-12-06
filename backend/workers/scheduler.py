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

# Daily sentiment pipeline — 07:00 UTC (before US market open)
scheduler.add_job(
    func=run_daily_sentiment_pipeline,
    trigger="cron",
    hour=7,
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
        log.info("APScheduler started (daily_sentiment @ 07:00 UTC, "
                 "screener_earnings_refresh @ 06:00 UTC)")


def stop_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
        log.info("APScheduler stopped")


def trigger_ondemand_scrape(ticker: str) -> None:
    """
    Immediately dispatch an on-demand scrape job for a newly added ticker.
    Runs in the scheduler's thread pool (non-blocking).
    """
    import threading

    from workers.sentiment_pipeline import run_ondemand_ticker_scrape

    thread = threading.Thread(
        target=run_ondemand_ticker_scrape,
        args=(ticker,),
        name=f"ondemand-scrape-{ticker}",
        daemon=True,
    )
    thread.start()
    log.info(f"On-demand scrape dispatched for {ticker}")
