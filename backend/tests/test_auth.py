"""
The token check every HTTP route depends on (core.auth), against local Supabase:
real tokens from its Auth server, and its JWKS for the ES256 public keys.
"""

import base64
import json

import jwt
import pytest

from routers import tickers
from tests.helpers import SEEDED_IDS, auth_header, client_for, make_token, token_for

SEEDED_TICKERS = {"AAPL", "NVDA", "ASML", "MU"}


def get_tickers(headers: dict):
    return client_for(tickers.router).get("/api/tickers", headers=headers)


def test_a_real_login_reaches_the_route_and_reads_the_database():
    token = token_for("analyst")
    assert jwt.get_unverified_header(token)["alg"] == "ES256"  # verified via the JWKS
    r = get_tickers(auth_header(token))
    assert r.status_code == 200
    rows = {t["ticker"]: t for t in r.json()}
    assert SEEDED_TICKERS <= rows.keys()
    assert rows["NVDA"]["added_by"] == "analyst@kancil.test"


def test_the_claims_are_the_logged_in_users():
    from core.auth import verify_token

    claims = verify_token(token_for("admin"))
    assert claims["sub"] == SEEDED_IDS["admin"]
    assert claims["email"] == "admin@kancil.test"
    assert claims["aud"] == "authenticated"


def test_an_hs256_token_signed_with_the_project_secret_is_accepted():
    assert get_tickers(auth_header(make_token())).status_code == 200


def test_missing_token_is_401():
    assert get_tickers({}).status_code == 401


def _unsigned_claims(**drop):
    """An HS256 token signed with the real secret but missing some claims."""
    from core.config import settings

    claims = {"sub": SEEDED_IDS["analyst"], "aud": "authenticated",
              "iss": f"{settings.supabase_url.rstrip('/')}/auth/v1", "exp": 4102444800}
    for k in drop:
        claims.pop(k)
    return jwt.encode(claims, settings.supabase_jwt_secret, algorithm="HS256")


def test_hs256_can_be_switched_off(monkeypatch):
    from core.config import settings

    monkeypatch.setattr(settings, "allow_hs256", False)
    assert get_tickers(auth_header(make_token())).status_code == 401
    assert get_tickers(auth_header(token_for("analyst"))).status_code == 200  # ES256 still works


def _tampered(token: str) -> str:
    """The same signed token with its payload changed to another user."""
    header, payload, signature = token.split(".")
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    claims["sub"] = SEEDED_IDS["admin"]
    forged = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"{header}.{forged}.{signature}"


OTHER_SECRET = "some-other-secret-that-is-32-bytes-long"


@pytest.mark.parametrize("make, detail", [
    (lambda: make_token(expires_in=-60), "Token has expired"),
    (lambda: make_token(secret=OTHER_SECRET), "Invalid or expired token"),
    (lambda: make_token(aud="anon"), "Invalid or expired token"),
    (lambda: _tampered(token_for("analyst")), "Invalid or expired token"),
    (lambda: make_token(iss="https://evil.example/auth/v1"), "Invalid or expired token"),
    (lambda: _unsigned_claims(exp=1), "Invalid or expired token"),
    (lambda: _unsigned_claims(sub=1), "Invalid or expired token"),
    (lambda: _unsigned_claims(iss=1), "Invalid or expired token"),
    (lambda: "not-a-jwt", "Invalid or expired token"),
    (lambda: jwt.encode({"sub": "x", "aud": "authenticated"}, "k" * 64, algorithm="HS512"),
     "Invalid or expired token"),
], ids=["expired", "wrong-secret", "wrong-audience", "wrong-issuer", "no-exp", "no-sub",
        "no-iss", "tampered-es256", "garbage", "hs512"])
def test_bad_tokens_are_401(make, detail):
    r = get_tickers(auth_header(make()))
    assert r.status_code == 401
    assert r.json()["detail"] == detail

