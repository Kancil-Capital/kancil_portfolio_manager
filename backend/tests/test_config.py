"""
The JWT secret is required and at least 32 characters (issue #30): PyJWT accepts
tokens signed with an empty or short HS256 key, so a missing or weak secret has
to stop the app from starting rather than be checked per request.
"""

import pytest
from pydantic import ValidationError

from core.config import Settings


def load(monkeypatch, secret: str | None) -> Settings:
    # Only what the test sets: no .env files, no secret from the environment
    monkeypatch.delenv("SUPABASE_JWT_SECRET", raising=False)
    if secret is not None:
        monkeypatch.setenv("SUPABASE_JWT_SECRET", secret)
    return Settings(_env_file=None)


def test_missing_secret_stops_startup(monkeypatch):
    with pytest.raises(ValidationError, match="supabase_jwt_secret"):
        load(monkeypatch, None)


@pytest.mark.parametrize("secret", ["", "your-jwt-secret", "x" * 31])
def test_empty_or_short_secret_stops_startup(monkeypatch, secret):
    with pytest.raises(ValidationError, match="at least 32 characters"):
        load(monkeypatch, secret)


def test_a_32_character_secret_is_accepted(monkeypatch):
    assert load(monkeypatch, "x" * 32).supabase_jwt_secret == "x" * 32


def test_hs256_can_be_disabled_only_with_a_supabase_url(monkeypatch):
    monkeypatch.setenv("ALLOW_HS256", "false")
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    with pytest.raises(ValidationError, match="needs SUPABASE_URL"):
        load(monkeypatch, "x" * 32)
    monkeypatch.setenv("SUPABASE_URL", "https://abc.supabase.co")
    assert load(monkeypatch, "x" * 32).allow_hs256 is False
