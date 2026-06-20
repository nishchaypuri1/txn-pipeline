"""
Centralised application configuration.

All environment variables are loaded once here via pydantic-settings and
imported elsewhere as `from app.core.config import settings`.
"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Database
    database_url: str = "postgresql://txnuser:txnpass@db:5432/txndb"

    # Celery / Redis
    celery_broker_url: str = "redis://redis:6379/0"
    celery_result_backend: str = "redis://redis:6379/1"

    # LLM
    gemini_api_key: str = ""
    gemini_model: str = "gemini-1.5-flash"

    # App
    app_env: str = "development"
    log_level: str = "INFO"
    max_upload_mb: int = 10

    # Categories the LLM (or fallback) is allowed to assign
    allowed_categories: tuple[str, ...] = (
        "Food",
        "Shopping",
        "Travel",
        "Transport",
        "Utilities",
        "Cash Withdrawal",
        "Entertainment",
        "Other",
    )

    # Merchants considered "domestic-only" (INR-only brands) for anomaly rule
    domestic_only_merchants: tuple[str, ...] = ("Swiggy", "Ola", "IRCTC")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
