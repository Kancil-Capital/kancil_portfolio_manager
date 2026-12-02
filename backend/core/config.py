from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", ".env.local"), env_file_encoding="utf-8", extra="ignore"
    )

    supabase_url: str = ""
    supabase_secret_key: str = ""
    # Publishable (anon) key: the backend reads group content as the user with it,
    # so Postgres RLS checks access a second time
    supabase_publishable_key: str = ""
    supabase_jwt_secret: str = ""
    alpha_vantage_api_key: str = ""

    cors_origins: list[str] = ["http://localhost:3000"]
    # The frontend's public URL; invite emails link to {app_url}/set-password
    app_url: str = "http://localhost:3000"

    # How many tickers the firm doesn't track yet one person can add per (UTC) day.
    # Each one starts a scrape and spends shared Alpha Vantage quota (25 calls/day).
    new_tickers_per_user_per_day: int = 5

    # Path to trained XGBoost model (relative to backend/ dir)
    pead_model_path: str = "../models/pead_model.joblib"


settings = Settings()
