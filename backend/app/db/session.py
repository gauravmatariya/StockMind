"""Database engine and session lifecycle (Supavisor NullPool + psycopg3 safe)."""

from __future__ import annotations

from collections.abc import Generator
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import get_settings

_UNSUPPORTED_QUERY_PARAMS = frozenset({"supa", "pgbouncer"})

_engine: Engine | None = None
_engine_url: str | None = None
_session_factory: sessionmaker[Session] | None = None


def sanitize_postgres_url(raw_url: str) -> str:
    """Sanitize PostgreSQL URLs for psycopg3 on Supavisor / Vercel Marketplace.

    Ensures `postgresql+psycopg://` scheme and strips `supa` / `pgbouncer` query
    parameters while preserving `sslmode` and other valid libpq parameters.
    """
    url = raw_url.strip()
    if url.startswith("sqlite"):
        return url
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    elif url.startswith("postgresql+psycopg2://"):
        url = "postgresql+psycopg://" + url[len("postgresql+psycopg2://") :]

    parsed = urlparse(url)
    if not parsed.scheme.startswith("postgresql"):
        return url

    clean_params = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if k.lower() not in _UNSUPPORTED_QUERY_PARAMS
    ]
    return urlunparse(parsed._replace(query=urlencode(clean_params)))


def create_db_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy 2.0 Engine tailored to Supavisor or SQLite."""
    clean_url = sanitize_postgres_url(database_url)
    if clean_url.startswith("sqlite"):
        engine = create_engine(
            clean_url,
            connect_args={"check_same_thread": False},
            future=True,
        )

        @event.listens_for(engine, "connect")
        def _enable_sqlite_fks(dbapi_conn, _connection_record) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        return engine

    return create_engine(
        clean_url,
        poolclass=NullPool,
        connect_args={"prepare_threshold": None},
        pool_pre_ping=True,
        future=True,
    )


def get_engine() -> Engine:
    """Return singleton engine bound to current effective database URL."""
    global _engine, _engine_url, _session_factory
    target_url = sanitize_postgres_url(get_settings().get_effective_database_url())
    if _engine is None or _engine_url != target_url:
        if _engine is not None:
            _engine.dispose()
        _engine = create_db_engine(target_url)
        _engine_url = target_url
        _session_factory = sessionmaker(
            bind=_engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
            class_=Session,
        )
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return configured sessionmaker."""
    get_engine()
    assert _session_factory is not None
    return _session_factory


def reset_db_engine() -> None:
    """Dispose cached engine/sessionmaker (used during isolated tests)."""
    global _engine, _engine_url, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _engine_url = None
    _session_factory = None


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy Session."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
