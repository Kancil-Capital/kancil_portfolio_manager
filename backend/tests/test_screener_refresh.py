"""
Earnings-triggered refresh: a company is re-scraped once its earnings date (plus a
few days for Yahoo to publish) has passed since its last scrape, and only then.
"""

from datetime import date

import pytest

from screener import refresh
from screener.config_loader import load_config

TODAY = date(2026, 12, 6)


def snap(ticker, next_date, scraped_at):
    return {"ticker": ticker, "next_earnings_date": next_date, "scraped_at": scraped_at}


@pytest.mark.parametrize("next_date, scraped_at, due", [
    ("2026-11-30", "2026-11-20T10:00:00+00:00", True),   # reported, lag passed
    ("2026-12-05", "2026-11-20T10:00:00+00:00", False),  # reported, Yahoo may lag
    ("2026-11-30", "2026-12-04T10:00:00Z", False),       # already re-scraped after
    ("2027-01-30", "2026-11-20T10:00:00+00:00", False),  # not reported yet
    (None, "2026-11-20T10:00:00+00:00", False),          # no known date
    ("2026-11-30", None, False),
])
def test_due_for_refresh(next_date, scraped_at, due):
    assert refresh.due_for_refresh([snap("XOM", next_date, scraped_at)], TODAY) == (
        ["XOM"] if due else [])


def test_refresh_reported_scrapes_only_due(monkeypatch):
    monkeypatch.setattr(refresh.db, "get_screener_snapshots", lambda cycle: [
        snap("BP.L", "2026-11-01", "2026-10-20T00:00:00+00:00"),
        snap("XOM", "2027-02-01", "2026-11-20T00:00:00+00:00"),
    ])
    scraped = []
    monkeypatch.setattr(refresh.scrape, "scrape_tickers",
                        lambda tickers, cycle: scraped.append((tickers, cycle)) or len(tickers))
    assert refresh.refresh_reported(load_config(), TODAY) == 1
    assert scraped == [(["BP.L"], load_config().cycle)]


def test_refresh_reported_with_nothing_due_scrapes_nothing(monkeypatch):
    monkeypatch.setattr(refresh.db, "get_screener_snapshots", lambda cycle: [])
    monkeypatch.setattr(refresh.scrape, "scrape_tickers", lambda *a: pytest.fail("scraped"))
    assert refresh.refresh_reported(load_config(), TODAY) == 0


def test_run_scheduled_refresh_never_raises(monkeypatch, caplog):
    def boom(cfg):
        raise RuntimeError("supabase down")
    monkeypatch.setattr(refresh, "refresh_reported", boom)
    refresh.run_scheduled_refresh()
    assert "supabase down" in caplog.text
