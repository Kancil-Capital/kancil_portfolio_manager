"""
workers/scheduler.py
APScheduler job definitions.
BackgroundScheduler runs in a daemon thread alongside FastAPI.
Start/stop is handled via FastAPI lifespan in main.py.
"""

import logging

from apscheduler.schedulers.background import BackgroundScheduler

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


def start_scheduler() -> None:
    if not scheduler.running:
        scheduler.start()
        log.info("APScheduler started (daily_sentiment @ 22:00 UTC)")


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
