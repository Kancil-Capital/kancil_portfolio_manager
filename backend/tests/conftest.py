"""
Backend tests run against the local Supabase stack (see tests/helpers.py).

Before any test runs, this checks that settings point at a local Supabase and
that it's up, so a test can never write to production.
"""

import uuid
from collections.abc import Iterator
from urllib.parse import urlparse

import httpx
import pytest

import db.supabase as db
from core import authz
from core.config import settings

LOCAL_HOSTS = {"127.0.0.1", "localhost"}

# Tests must never spend the shared Alpha Vantage quota (25 calls a day)
settings.alpha_vantage_api_key = ""


def pytest_sessionstart(session):
    url = settings.supabase_url
    if urlparse(url).hostname not in LOCAL_HOSTS:
        pytest.exit(
            f"Backend tests only run against local Supabase, but SUPABASE_URL is {url!r}. "
            "Run `make db-env` to point the backend at it.",
            returncode=2,
        )
    try:
        httpx.get(f"{url}/auth/v1/health", headers={"apikey": settings.supabase_secret_key},
                  timeout=5).raise_for_status()
    except httpx.HTTPError as e:
        pytest.exit(f"Local Supabase isn't reachable at {url} ({e}). Run `make db-start`.",
                    returncode=2)


@pytest.fixture(autouse=True)
def _fresh_principal_cache() -> Iterator[None]:
    """No test sees a principal another test cached (core.authz keeps them 30 s)."""
    authz.clear_principal_cache()
    yield
    authz.clear_principal_cache()


@pytest.fixture
def principal_lookups(monkeypatch) -> list[str]:
    """Records every user id core.authz looks up in the database, in order.
    The lookups still go to the real get_principal."""
    calls: list[str] = []
    real = db.get_principal

    def spy(user_id: str) -> dict:
        calls.append(user_id)
        return real(user_id)

    monkeypatch.setattr(db, "get_principal", spy)
    return calls


@pytest.fixture
def restore_tickers() -> Iterator[None]:
    """Snapshot tracked_tickers and group_tickers, and put them back exactly
    afterwards, so a test can add, change and remove rows freely."""
    client = db.get_client()
    tables = {"tracked_tickers": ("ticker",), "group_tickers": ("group_id", "ticker")}
    before = {t: client.table(t).select("*").execute().data for t in tables}
    yield
    for table, key in reversed(tables.items()):   # group_tickers first: it references tickers
        keep = {tuple(r[k] for k in key) for r in before[table]}
        for row in client.table(table).select(",".join(key)).execute().data:
            if tuple(row[k] for k in key) not in keep:
                query = client.table(table).delete()
                for k in key:
                    query = query.eq(k, row[k])
                query.execute()
    for table, key in tables.items():
        if before[table]:
            client.table(table).upsert(before[table], on_conflict=",".join(key)).execute()


@pytest.fixture
def screener_cycle() -> Iterator[str]:
    """A throwaway screener cycle id. Its universe rows (and, by cascade, their
    snapshots) are deleted afterwards, so seed.sql's 2026-C1 is never touched."""
    cycle = f"test-{uuid.uuid4().hex[:8]}"
    yield cycle
    db.get_client().table("screener_universe").delete().eq("cycle", cycle).execute()
