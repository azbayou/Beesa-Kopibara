from functools import lru_cache
import json
from typing import Annotated, Any

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    APP_NAME: str = "Beesa Omnichannel API"
    APP_VERSION: str = "0.2.0"

    # Local Serving Postgres connection (`produck`: only `mart` and `app` schemas)
    DATABASE_URL: str = (
        "postgresql+asyncpg://role_fastapi:changeme@postgres-data:5432/produck"
    )
    DB_POOL_SIZE: int = 5
    DB_MAX_OVERFLOW: int = 10

    # Airflow REST API (VM1 via Tailscale private IP)
    AIRFLOW_API_URL: str = "http://100.64.0.1:8080/api/v1"
    AIRFLOW_USERNAME: str = "admin"
    AIRFLOW_PASSWORD: str = "airflow"
    AIRFLOW_ADHOC_DAG_ID: str = "dag_ad_hoc_csv_ingest"

    # Optional API Key for X-API-Key header validation (disabled when empty)
    API_KEY: str = ""

    # API docs & upload guardrails
    ENABLE_DOCS: bool = False
    MAX_CSV_UPLOAD_MB: int = 10

    # CORS & Observability
    CORS_ORIGINS: Annotated[list[str], NoDecode] = ["*"]
    FRESHNESS_MAX_AGE_HOURS: int = 24

    # WAHA WhatsApp Gateway & n8n Shop/Analytics Webhooks
    WAHA_API_URL: str = "http://waha:3000"
    WAHA_API_KEY: str = ""
    WAHA_SESSION: str = "default"
    N8N_BASE_URL: str = "http://n8n:5678"
    N8N_SHOP_WAHA_WEBHOOK_URL: str = ""
    N8N_KAFI_WEBHOOK_URL: str = ""
    N8N_MOCK_LOGISTIC_WEBHOOK_URL: str = ""
    N8N_DIVISION_NOTIFY_WEBHOOK_URL: str = "http://n8n:5678/webhook/beesa-notify"
    N8N_WEBHOOK_SECRET: str = ""

    # Optional OpenAI Shopping Assistant
    OPENAI_API_KEY: str = ""
    OPENAI_SHOP_MODEL: str = "gpt-6-luna"

    # Google OAuth2 & Session RBAC
    GOOGLE_AUTH_ENABLED: bool = False
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = ""
    AUTH_SESSION_SECRET: str = ""
    AUTH_SESSION_TTL_HOURS: int = 24
    AUTH_BOOTSTRAP_EXECUTIVE_EMAILS: str = ""
    AUTH_COOKIE_NAME: str = "beesa_session"
    AUTH_STATE_COOKIE_NAME: str = "beesa_oauth_state"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def ensure_asyncpg_driver(cls, value: str) -> str:
        """Normalize standard postgresql:// URLs to use the asyncpg driver."""
        if isinstance(value, str):
            if value.startswith("postgres://"):
                return value.replace("postgres://", "postgresql+asyncpg://", 1)
            if value.startswith("postgresql://"):
                return value.replace("postgresql://", "postgresql+asyncpg://", 1)
        return value

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: Any) -> list[str]:
        """Support JSON array or comma-separated string for CORS_ORIGINS."""
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return ["*"]
            if stripped.startswith("["):
                return json.loads(stripped)
            return [item.strip() for item in stripped.split(",") if item.strip()]
        return value


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()


settings = get_settings()
