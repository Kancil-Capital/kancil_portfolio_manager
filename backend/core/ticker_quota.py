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


def has_room(user_id: str) -> bool:
    """Is a slot left today? Doesn't use one, so a request can be turned away
    before it does any expensive work."""
    with _lock:
        return _used(user_id, _today()) < settings.new_tickers_per_user_per_day


def take(user_id: str) -> date | None:
    """Use one of today's slots and return the UTC day it was charged to, or None
    (and nothing used) if none are left. Pass the day to give_back()."""
    today = _today()
    with _lock:
        used = _used(user_id, today)
        if used >= settings.new_tickers_per_user_per_day:
            return None
        _counts[user_id] = (today, used + 1)
        return today


def give_back(user_id: str, day: date) -> None:
    """Return the slot take() charged to `day`, e.g. when the ticker wasn't created
    after all. Only if the count is still that day's: after midnight UTC the slot
    belongs to a day that has already reset, and today's count must not drop."""
    with _lock:
        stored_day, used = _counts.get(user_id, (day, 0))
        if stored_day == day and used > 0:
            _counts[user_id] = (day, used - 1)


def clear() -> None:
    with _lock:
        _counts.clear()
