"""
screener/refresh.py
Earnings-triggered refresh: re-scrape a company's statements once it has reported,
instead of scraping the whole universe every night.

The cycle scrape stores each company's next earnings date (from
market_service.get_upcoming_earnings). A daily job re-scrapes the companies whose
date passed after their last scrape; the re-scrape stores the following date.
"""

import logging
from datetime import date, datetime, timedelta

import db.supabase as db
from screener import pipeline, scrape
from screener.config import ScreenerConfig
from screener.config_loader import get_config

log = logging.getLogger(__name__)

# Yahoo takes a few days to publish new statements after a company reports
REPORT_LAG_DAYS = 3


def due_for_refresh(snapshots: list[dict], today: date | None = None) -> list[str]:
    """Tickers that reported (plus the lag) after their snapshot was last scraped."""
    today = today or date.today()
    due = []
    for s in snapshots:
        if not s.get("next_earnings_date") or not s.get("scraped_at"):
            continue
        ready = date.fromisoformat(s["next_earnings_date"]) + timedelta(days=REPORT_LAG_DAYS)
        scraped = datetime.fromisoformat(s["scraped_at"].replace("Z", "+00:00")).date()
        if scraped < ready <= today:
            due.append(s["ticker"])
    return due


def refresh_reported(config: ScreenerConfig, today: date | None = None) -> int:
    """Re-scrape the cycle's companies that have reported. Returns how many were stored."""
    due = due_for_refresh(db.get_screener_snapshots(config.cycle), today)
    if not due:
        return 0
    log.info(f"Screener refresh after earnings: {', '.join(due)}")
    stored = scrape.scrape_tickers(due, config.cycle)
    if stored:
        pipeline.invalidate_cache()
    return stored


def run_scheduled_refresh() -> None:
    """Scheduler entry point: never raises, so one bad day doesn't kill the job."""
    try:
        refresh_reported(get_config())
    except Exception as e:
        log.error(f"Screener earnings refresh failed: {e}")
