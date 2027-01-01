"""
Helpers for the backend tests. Tests run against the local Supabase stack:
`make test` starts it, and conftest.py refuses to run against any other URL.
Run `make db-reset` after switching branches so the schema and seed match.

- `token_for(name)` logs in as a seed.sql user (e.g. "analyst" for
  analyst@kancil.test) through local Supabase Auth and returns a real access
  token. Tokens are cached for the test session; `login(name)` always logs in
  afresh (e.g. after changing the user's metadata).
- `make_token(...)` signs a token by hand with the local JWT secret, for the
  tokens Supabase would never issue: expired, wrong key, wrong audience.
- `client_for(*routers)` builds a bare app from only the given routers. It
  skips main.py, so no ML models load and the scheduler doesn't start.

Usage:
    from tests.helpers import auth_header, client_for, token_for

    def test_list():
        headers = auth_header(token_for("analyst"))
        r = client_for(tickers.router).get("/api/tickers", headers=headers)
        assert r.status_code == 200
"""

import functools
import time
import uuid

import httpx
import jwt
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from core.config import settings

# Every seed.sql login uses this password
SEED_PASSWORD = "kancil-local-dev"

# seed.sql users: name (the part before @kancil.test) -> user id
SEEDED_IDS = {
    "admin": "11111111-1111-1111-1111-111111111111",     # admin (CTO, CIO)
    "analyst": "22222222-2222-2222-2222-222222222222",   # member, Alpha analyst
    "pm": "44444444-4444-4444-4444-444444444444",        # member, Alpha PM
    "analyst2": "55555555-5555-5555-5555-555555555555",  # member, Beta analyst
    "viewer": "66666666-6666-6666-6666-666666666666",    # readonly
}

# seed.sql groups
ALPHA_ID = "a1a1a1a1-0000-0000-0000-000000000001"
BETA_ID = "b2b2b2b2-0000-0000-0000-000000000002"


# ── Tokens ─────────────────────────────────────────────────────────────────────

def login(name: str) -> str:
    """Log in as a seed.sql user through local Supabase Auth; returns the access token."""
    r = httpx.post(
        f"{settings.supabase_url}/auth/v1/token",
        params={"grant_type": "password"},
        headers={"apikey": settings.supabase_secret_key},
        json={"email": f"{name}@kancil.test", "password": SEED_PASSWORD},
        timeout=10,
    )
    r.raise_for_status()
    return r.json()["access_token"]


@functools.cache
def token_for(name: str) -> str:
    """A real access token for a seed.sql user, cached for the test session."""
    return login(name)


def make_token(
    sub: str | None = None,
    email: str = "analyst@kancil.test",
    *,
    secret: str | None = None,
    expires_in: int = 3600,
    **claims,
) -> str:
    """Sign an HS256 token shaped like a Supabase access token, with the local
    JWT secret unless `secret` is given. Extra keyword arguments become claims,
    e.g. `make_token(aud="anon")`. A negative `expires_in` gives an expired token.
    """
    now = int(time.time())
    payload = {
        "sub": sub or str(uuid.uuid4()),
        "email": email,
        "aud": "authenticated",
        "iss": f"{settings.supabase_url.rstrip('/')}/auth/v1",
        "role": "authenticated",
        "iat": now,
        "exp": now + expires_in,
        "app_metadata": {},
        "user_metadata": {},
        **claims,
    }
    return jwt.encode(payload, secret or settings.supabase_jwt_secret, algorithm="HS256")


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# ── App ────────────────────────────────────────────────────────────────────────

def client_for(*routers: APIRouter) -> TestClient:
    """A TestClient for a bare FastAPI app with only these routers (no lifespan)."""
    app = FastAPI()
    for router in routers:
        app.include_router(router)
    return TestClient(app)
