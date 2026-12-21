"""Shared pytest fixtures backed by real isolated PostgreSQL (pgserver)."""

from __future__ import annotations

import os
from collections.abc import Generator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.config import Settings, clear_settings_cache
from app.db import reset_db_state, resolve_database_urls
from app.main import create_app


@pytest.fixture(scope="session")
def pg_test_env(tmp_path_factory: pytest.TempPathFactory) -> Generator[dict[str, str], None, None]:
    """Start an isolated pgserver cluster for integration tests and apply Alembic migrations."""
    pgdata = tmp_path_factory.mktemp("pgdata")
    storage_dir = tmp_path_factory.mktemp("storage")
    chroma_dir = tmp_path_factory.mktemp("chroma")

    os.environ["APP_ENV"] = "test"
    os.environ["APP_MODE"] = "demo"
    os.environ["DATABASE_URL"] = ""
    os.environ["LOCAL_PGDATA_DIR"] = str(pgdata)
    os.environ["LOCAL_STORAGE_DIR"] = str(storage_dir)
    os.environ["LOCAL_CHROMA_DIR"] = str(chroma_dir)
    os.environ["DEMO_AUTH_SECRET"] = "test-demo-secret-1234567890-extra-bytes"
    os.environ["MCP_INTERNAL_AUTH_SECRET"] = "test-mcp-secret-1234567890-extra-bytes"
    os.environ["ENABLE_IMAGE_CLASSIFIER"] = "false"

    clear_settings_cache()
    reset_db_state()
    sa_url, pg_url = resolve_database_urls()

    backend_dir = Path(__file__).resolve().parents[1]
    alembic_cfg = Config(str(backend_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(backend_dir / "migrations"))
    alembic_cfg.set_main_option("sqlalchemy.url", sa_url)
    command.upgrade(alembic_cfg, "head")

    yield {"sa_url": sa_url, "pg_url": pg_url, "storage_dir": str(storage_dir)}

    reset_db_state()
    clear_settings_cache()


@pytest.fixture()
def test_settings(pg_test_env: dict[str, str]) -> Settings:
    clear_settings_cache()
    return Settings(
        app_env="test",
        app_mode="demo",
        database_url=pg_test_env["pg_url"],
        local_storage_dir=pg_test_env["storage_dir"],
        demo_auth_secret="test-demo-secret-1234567890-extra-bytes",
        mcp_internal_auth_secret="test-mcp-secret-1234567890-extra-bytes",
        rate_limit_requests_per_minute=500,
    )


@pytest.fixture()
def client(test_settings: Settings) -> Generator[TestClient, None, None]:
    from app.config import get_settings

    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    with TestClient(app) as test_client:
        yield test_client
