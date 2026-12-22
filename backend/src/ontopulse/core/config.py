"""Application configuration backed by pydantic-settings."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_prefix="ONTOPULSE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    # PostgreSQL 17 + pgvector
    database_url: str = "postgresql+asyncpg://ontopulse:ontopulse@localhost:5432/ontopulse"
    database_sync_url: str = "postgresql+psycopg://ontopulse:ontopulse@localhost:5432/ontopulse"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_echo: bool = False

    # Security & credential encryption
    secret_key: str = "dev-secret-key-change-in-production-32chars"
    encryption_key: str = ""
    # Optional control-plane auth token (when non-empty, requires X-Admin-Token or Bearer token)
    admin_token: str = ""
    oidc_issuer: str = ""
    oidc_redirect_uri: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: str = ""
    oidc_grants: dict[str, str] = Field(default_factory=dict)
    alert_channels: list[dict[str, str]] = Field(default_factory=list)
    require_business_checks: bool = False
    redact_pii_for_llm: bool = True

    # Persistent local cache directory (for shallow Git repo clones & uploaded docs)
    data_dir: str = "/tmp/ontopulse_data"

    # LLM / Embedding configuration (model-agnostic OpenAI-compatible)
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o"
    eval_judge_model: str = ""
    embedding_model: str = "text-embedding-3-small"
    embedding_dim: int = 1536

    # Connector & safety limits
    query_timeout_seconds: int = Field(default=15, ge=1, le=300)
    max_sample_rows: int = Field(default=5000, ge=10, le=100000)
    max_exact_count_rows: int = Field(default=100_000, ge=1000, le=10_000_000)
    max_profile_columns: int = Field(default=40, ge=1, le=500)
    max_top_k_values: int = Field(default=20, ge=1, le=100)
    max_file_size_mb: int = Field(default=50, ge=1, le=500)

    # Distributed resilience & 3-tier RPM rate limiting (Redis optional; falls back to memory)
    redis_url: str = ""
    rate_limit_global_rpm: int = Field(default=600, ge=0, le=100000)
    rate_limit_source_rpm: int = Field(default=180, ge=0, le=100000)
    rate_limit_actor_rpm: int = Field(default=120, ge=0, le=100000)

    # Worker settings
    worker_poll_interval: float = Field(default=1.0, ge=0.1, le=60.0)
    worker_concurrency: int = Field(default=4, ge=1, le=32)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton settings."""
    return Settings()
