from urllib.parse import urlparse

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_APP_URL = "http://localhost:3000"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", ".env.local"), env_file_encoding="utf-8", extra="ignore"
    )

    supabase_url: str = ""
    supabase_secret_key: str = ""
    # Publishable (anon) key: the backend reads group content as the user with it,
    # so Postgres RLS checks access a second time
    supabase_publishable_key: str = ""
    # Required, 32+ characters: PyJWT accepts tokens signed with an empty or short
    # HS256 key, so a missing or weak secret must stop the app from starting.
    supabase_jwt_secret: str = Field(min_length=32)
    # Set false once the project uses asymmetric signing keys, so a leaked or
    # guessed shared secret can't mint tokens at all.
    allow_hs256: bool = True
    alpha_vantage_api_key: str = ""

    cors_origins: list[str] = ["http://localhost:3000"]
    # The frontend's public URL; invite emails link to {app_url}/set-password
    app_url: str = DEFAULT_APP_URL

    # How many tickers the firm doesn't track yet one person can add per (UTC) day.
    # Each one starts a scrape and spends shared Alpha Vantage quota (25 calls/day).
    new_tickers_per_user_per_day: int = 5

    # Path to trained XGBoost model (relative to backend/ dir)
    pead_model_path: str = "../models/pead_model.joblib"


    @model_validator(mode="after")
    def _a_token_method_is_configured(self) -> "Settings":
        # With HS256 off, tokens are checked against the project's JWKS and issuer,
        # which both come from SUPABASE_URL.
        if not self.allow_hs256 and not self.supabase_url:
            raise ValueError(
                "ALLOW_HS256=false needs SUPABASE_URL so tokens can be verified via JWKS"
            )
        return self

    @property
    def invite_links_would_point_at_localhost(self) -> bool:
        """APP_URL was left at its local default while Supabase is remote, so an
        invite email would link to the admin's own localhost."""
        host = urlparse(self.supabase_url).hostname
        remote = bool(host) and host not in ("localhost", "127.0.0.1", "::1")
        return remote and self.app_url.rstrip("/") == DEFAULT_APP_URL


settings = Settings()
