"""Alembic migration environment for StockMind."""

from __future__ import annotations

import os
import sys
from logging.config import fileConfig
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from sqlalchemy import engine_from_config, pool

from alembic import context

_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.core.config import get_settings, is_placeholder  # noqa: E402
from app.db import models as _models  # noqa: E402, F401
from app.db.base import Base  # noqa: E402

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

_UNSUPPORTED_PARAMS = frozenset({"supa", "pgbouncer"})


def sanitize_alembic_url(raw_url: str) -> str:
    """Normalize Postgres scheme and strip unsupported Supabase query params."""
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

    filtered = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if k.lower() not in _UNSUPPORTED_PARAMS
    ]
    return urlunparse(parsed._replace(query=urlencode(filtered)))


def _resolve_migration_url() -> str:
    test_url = os.getenv("TEST_DATABASE_URL")
    if not is_placeholder(test_url):
        return sanitize_alembic_url(test_url)  # type: ignore[arg-type]

    cfg_url = config.get_main_option("sqlalchemy.url")
    # If caller explicitly overrode sqlalchemy.url via alembic.ini/Config in tests, honor it
    if cfg_url and not cfg_url.endswith("stockmind_dev.db"):
        return sanitize_alembic_url(cfg_url)

    settings = get_settings()
    return sanitize_alembic_url(settings.get_migration_database_url())


def run_migrations_offline() -> None:
    url = _resolve_migration_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = _resolve_migration_url()
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = url
    connect_args: dict[str, object] = {}
    if url.startswith("postgresql+psycopg://"):
        connect_args["prepare_threshold"] = None

    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=url.startswith("sqlite"),
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
