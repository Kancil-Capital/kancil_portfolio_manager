"""
Backend tests run against the local Supabase stack (see tests/helpers.py).

Before any test runs, this checks that settings point at a local Supabase and
that it's up, so a test can never write to production.
"""

from urllib.parse import urlparse

import httpx
import pytest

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
