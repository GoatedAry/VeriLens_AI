"""Application configuration and startup validation."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings loaded from environment and .env."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: Literal["development", "test", "staging", "production"] = "development"
    app_mode: Literal["demo", "live"] = "demo"
    frontend_origin: str = "http://localhost:5173"
    backend_host: str = "127.0.0.1"
    backend_port: int = 8000

    # Database
    database_url: str = ""
    local_pgdata_dir: str = ".pgdata"

    # Storage
    storage_backend: Literal["local", "supabase"] = "local"
    local_storage_dir: str = ".verilens_storage"

    # Supabase Auth & Storage
    supabase_url: str = ""
    supabase_publishable_key: str = ""
    supabase_jwt_issuer: str = ""
    supabase_jwt_audience: str = "authenticated"
    supabase_jwks_url: str = ""
    supabase_jwt_secret: str = ""
    supabase_storage_bucket: str = "verilens-private"
    supabase_server_key: str = ""

    # Explicit development/test demo JWT secret
    demo_auth_secret: str = "dev-only-demo-secret-change-me-32b"  # noqa: S105

    # Providers
    llm_provider: str = "groq"
    groq_api_key: str = ""
    llm_model: str = "llama-3.3-70b-versatile"
    search_provider: str = "tavily"
    tavily_api_key: str = ""
    fact_check_api_key: str = ""

    # RAG & ML
    chroma_mode: Literal["local", "http"] = "local"
    chroma_endpoint: str = ""
    local_chroma_dir: str = ".chroma_data"
    chroma_purge_via_worker: bool = False
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    nli_model: str = "MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli"
    image_classifier_model: str = "umm-maybe/AI-image-detector"
    enable_image_classifier: bool = True
    ocr_enabled: bool = True

    # MCP
    mcp_transport: Literal["streamable_http", "stdio"] = "streamable_http"
    mcp_internal_auth_secret: str = "dev-only-mcp-internal-secret-change-me-32b"  # noqa: S105
    mcp_web_endpoint: str = "http://127.0.0.1:8101/mcp"
    mcp_factcheck_endpoint: str = "http://127.0.0.1:8102/mcp"
    mcp_knowledge_endpoint: str = "http://127.0.0.1:8103/mcp"
    mcp_image_endpoint: str = "http://127.0.0.1:8104/mcp"
    mcp_management_endpoint: str = "http://127.0.0.1:8105/mcp"

    # Limits & Worker
    max_claims: int = Field(default=5, ge=1, le=10)
    max_additional_research: int = Field(default=2, ge=0, le=5)
    # Cooperative deadline controlling research retry passes in verifier_node (not a hard kill).
    job_timeout_seconds: int = Field(default=180, ge=10, le=1800)
    http_fetch_timeout_seconds: float = Field(default=15.0, ge=1.0, le=120.0)
    llm_timeout_seconds: float = Field(default=25.0, ge=1.0, le=180.0)
    mcp_tool_timeout_seconds: float = Field(default=45.0, ge=1.0, le=300.0)
    mcp_web_fetch_timeout_seconds: float | None = Field(default=None, ge=1.0, le=600.0)
    max_tool_calls: int = Field(default=60, ge=5, le=200)
    worker_concurrency: int = Field(default=1, ge=1, le=8)
    max_user_active_jobs: int = Field(default=2, ge=1, le=10)
    rate_limit_requests_per_minute: int = Field(default=60, ge=5, le=1000)
    max_upload_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)
    max_image_pixels: int = Field(default=20_000_000, ge=1024)
    pdf_max_bytes: int = Field(default=20 * 1024 * 1024, ge=1024, le=100 * 1024 * 1024)
    pdf_extract_timeout_seconds: float = Field(default=60.0, ge=1.0, le=300.0)
    pdf_max_pages: int = Field(default=100, ge=1, le=500)
    pdf_max_text_chars: int = Field(default=200_000, ge=1000, le=2_000_000)
    pdf_max_concurrent: int = Field(default=2, ge=1, le=8)
    log_level: str = "INFO"

    @model_validator(mode="after")
    def validate_security_invariants(self) -> Settings:
        """Fail fast on unsafe production or unconfigured live-mode settings."""
        if self.app_env == "production":
            if self.app_mode == "demo":
                raise ValueError("APP_MODE=demo is forbidden when APP_ENV=production.")
            if not self.database_url:
                raise ValueError("DATABASE_URL is required when APP_ENV=production.")
            if self.demo_auth_secret.startswith("dev-only-"):
                raise ValueError("Default demo_auth_secret must not be present in production.")
            if self.mcp_internal_auth_secret.startswith("dev-only-"):
                raise ValueError("Default mcp_internal_auth_secret is forbidden in production.")
            if "*" in self.frontend_origin:
                raise ValueError("Wildcard FRONTEND_ORIGIN is forbidden in production.")

        if self.app_mode == "live":
            has_jwks = bool(self.supabase_jwks_url or self.supabase_url)
            has_hmac = bool(self.supabase_jwt_secret)
            if not (has_jwks or has_hmac):
                raise ValueError(
                    "APP_MODE=live requires Supabase JWT verification config "
                    "(SUPABASE_URL/SUPABASE_JWKS_URL or SUPABASE_JWT_SECRET)."
                )
            if self.storage_backend == "supabase" and not (
                self.supabase_url and self.supabase_server_key
            ):
                raise ValueError(
                    "STORAGE_BACKEND=supabase requires SUPABASE_URL and SUPABASE_SERVER_KEY."
                )
        return self

    @property
    def resolved_jwks_url(self) -> str:
        """Return configured JWKS URL or standard Supabase auth JWKS path."""
        if self.supabase_jwks_url:
            return self.supabase_jwks_url
        if self.supabase_url:
            return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
        return ""

    @property
    def resolved_jwt_issuer(self) -> str:
        """Return expected JWT issuer."""
        if self.supabase_jwt_issuer:
            return self.supabase_jwt_issuer
        if self.supabase_url:
            return f"{self.supabase_url.rstrip('/')}/auth/v1"
        return ""

    @property
    def storage_root(self) -> Path:
        """Return local private storage directory path."""
        return Path(self.local_storage_dir).resolve()

    @property
    def resolved_mcp_web_fetch_timeout_seconds(self) -> float:
        """Return MCP timeout for web fetch/PDF extraction, never below fetch+PDF budgets."""
        if self.mcp_web_fetch_timeout_seconds is not None:
            return self.mcp_web_fetch_timeout_seconds
        return max(
            self.mcp_tool_timeout_seconds,
            self.http_fetch_timeout_seconds + self.pdf_extract_timeout_seconds + 15.0,
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()


def clear_settings_cache() -> None:
    """Clear settings cache (used in tests after env overrides)."""
    get_settings.cache_clear()
