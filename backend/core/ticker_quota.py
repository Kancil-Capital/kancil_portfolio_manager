"""
core/ticker_quota.py
A per-user daily cap on adding tickers the firm doesn't track yet.

Each new ticker starts a sentiment scrape and spends Alpha Vantage quota, which
the whole firm shares, so one person can add at most
settings.new_tickers_per_user_per_day of them per UTC day.

It counts additions, not rows, so deleting a ticker you added doesn't free a
slot. The count lives in this process's memory: it resets when the backend
restarts and assumes a single instance (like ticker_cache and the PEAD cache).
"""

import threading
from datetime import UTC, date, datetime

from core.config import settings

# user id -> (UTC day, additions that day)
_counts: dict[str, tuple[date, int]] = {}
_lock = threading.Lock()


def _today() -> date:
    return datetime.now(UTC).date()


def _used(user_id: str, today: date) -> int:
    day, used = _counts.get(user_id, (today, 0))
    return used if day == today else 0


def take(user_id: str) -> bool:
    """Use one of today's slots. False (and nothing used) if none are left."""
    today = _today()
    with _lock:
        used = _used(user_id, today)
        if used >= settings.new_tickers_per_user_per_day:
            return False
        _counts[user_id] = (today, used + 1)
        return True


def give_back(user_id: str) -> None:
    """Return a slot taken by take(), e.g. when the ticker wasn't created after all."""
    today = _today()
    with _lock:
        used = _used(user_id, today)
        if used > 0:
            _counts[user_id] = (today, used - 1)


def clear() -> None:
    with _lock:
        _counts.clear()
