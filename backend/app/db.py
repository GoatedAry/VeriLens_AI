"""Database engine, session management, and local pgserver lifecycle."""

from __future__ import annotations

import atexit
import logging
from collections.abc import Generator
from pathlib import Path
from threading import Lock
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings

logger = logging.getLogger(__name__)

_lock = Lock()
_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None
_pg_server: Any = None
_resolved_psycopg_url: str | None = None


def normalize_sqlalchemy_url(raw_url: str) -> str:
    """Convert standard postgres:// or postgresql:// URI to SQLAlchemy psycopg3 dialect."""
    if raw_url.startswith("postgres://"):
        return "postgresql+psycopg://" + raw_url[len("postgres://") :]
    if raw_url.startswith("postgresql://"):
        return "postgresql+psycopg://" + raw_url[len("postgresql://") :]
    return raw_url


def normalize_psycopg_url(raw_url: str) -> str:
    """Convert SQLAlchemy psycopg URI to plain postgresql:// URI for psycopg/langgraph."""
    if raw_url.startswith("postgresql+psycopg://"):
        return "postgresql://" + raw_url[len("postgresql+psycopg://") :]
    if raw_url.startswith("postgres://"):
        return "postgresql://" + raw_url[len("postgres://") :]
    return raw_url


def _shutdown_pgserver() -> None:
    global _pg_server
    if _pg_server is not None:
        try:
            _pg_server.cleanup()
        except Exception as exc:
            logger.debug("pgserver cleanup ignored error: %s", exc)
        _pg_server = None


def resolve_database_urls(settings: Settings | None = None) -> tuple[str, str]:
    """Return (sqlalchemy_url, plain_psycopg_url), starting local pgserver if needed."""
    global _pg_server, _resolved_psycopg_url
    cfg = settings or get_settings()

    if cfg.database_url:
        sa_url = normalize_sqlalchemy_url(cfg.database_url)
        pg_url = normalize_psycopg_url(cfg.database_url)
        _resolved_psycopg_url = pg_url
        return sa_url, pg_url

    if cfg.app_env == "production":
        raise RuntimeError("DATABASE_URL must be configured in production.")

    with _lock:
        if _resolved_psycopg_url is None:
            import pgserver

            pgdata = Path(cfg.local_pgdata_dir).resolve()
            pgdata.mkdir(parents=True, exist_ok=True)
            _pg_server = pgserver.get_server(pgdata, cleanup_mode="stop")
            _resolved_psycopg_url = normalize_psycopg_url(_pg_server.get_uri())
            atexit.register(_shutdown_pgserver)

        return normalize_sqlalchemy_url(_resolved_psycopg_url), _resolved_psycopg_url


def get_engine(settings: Settings | None = None) -> Engine:
    """Return singleton SQLAlchemy engine."""
    global _engine, _session_factory
    if _engine is None:
        sa_url, _ = resolve_database_urls(settings)
        with _lock:
            if _engine is None:
                _engine = create_engine(
                    sa_url,
                    pool_pre_ping=True,
                    future=True,
                )
                _session_factory = sessionmaker(
                    bind=_engine,
                    autoflush=False,
                    autocommit=False,
                    expire_on_commit=False,
                    class_=Session,
                )
    return _engine


def get_session_factory(settings: Settings | None = None) -> sessionmaker[Session]:
    """Return SQLAlchemy sessionmaker bound to the active engine."""
    get_engine(settings)
    assert _session_factory is not None
    return _session_factory


def reset_db_state() -> None:
    """Dispose active engine and reset cached database state (used in tests)."""
    global _engine, _session_factory, _resolved_psycopg_url
    with _lock:
        if _engine is not None:
            _engine.dispose()
        _engine = None
        _session_factory = None
        _resolved_psycopg_url = None
        _shutdown_pgserver()


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy session."""
    factory = get_session_factory()
    db = factory()
    try:
        yield db
    finally:
        db.close()


def check_db_ready(settings: Settings | None = None) -> bool:
    """Verify PostgreSQL connectivity with a lightweight SELECT 1."""
    try:
        engine = get_engine(settings)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
