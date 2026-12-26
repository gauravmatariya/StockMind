"""Application settings and database URL sanitization for StockMind."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from pydantic_settings import BaseSettings, SettingsConfigDict

# Non-secret deterministic key used ONLY in local development / isolated test runs
# when TOKEN_ENCRYPTION_KEY is not configured. Production must supply a real Fernet key.
_DEV_ONLY_FALLBACK_FERNET_KEY = "c3RvY2ttaW5kLWRldi1vbmx5LW5vbi1zZWNyZXQta2V5"
# Valid 32-byte URL-safe base64 Fernet key generated strictly for local test/dev fallback:
_LOCAL_TEST_FERNET_KEY = "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="

_REPO_ROOT = Path(__file__).resolve().parents[3]
_BACKEND_DIR = Path(__file__).resolve().parents[2]
_ENV_FILES = (
    str(_BACKEND_DIR / ".env"),
    str(_BACKEND_DIR / ".env.local"),
    str(_REPO_ROOT / ".env"),
    str(_REPO_ROOT / ".env.local"),
)

_UNSUPPORTED_LIBPQ_PARAMS = frozenset({"supa", "pgbouncer"})


def is_placeholder(value: str | None) -> bool:
    """Return True if an env value is missing or an unconfigured template placeholder."""
    if value is None:
        return True
    stripped = value.strip()
    return not stripped or (stripped.startswith("<") and stripped.endswith(">"))


def sanitize_database_url(raw_url: str) -> str:
    """Normalize Postgres scheme to postgresql+psycopg:// and strip unsupported libpq params.

    Vercel's Supabase integration injects `?supa=base-pooler.x` and sometimes
    `pgbouncer=true` which cause psycopg3 `ProgrammingError: invalid URI query parameter`.
    We preserve valid params like `sslmode`.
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

    filtered_query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if k.lower() not in _UNSUPPORTED_LIBPQ_PARAMS
    ]
    new_query = urlencode(filtered_query)
    return urlunparse(parsed._replace(query=new_query))


class Settings(BaseSettings):
    """Typed application settings loaded from environment and `.env.local`."""

    model_config = SettingsConfigDict(
        env_file=_ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    APP_ENV: str = "development"
    APP_BASE_URL: str = "http://localhost:5173"
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    POSTGRES_URL: str | None = None
    DATABASE_URL: str | None = None
    POSTGRES_URL_NON_POOLING: str | None = None
    TEST_DATABASE_URL: str | None = None

    SUPABASE_URL: str | None = None
    SUPABASE_ANON_KEY: str | None = None
    SUPABASE_SERVICE_ROLE_KEY: str | None = None
    SUPABASE_JWT_SECRET: str | None = None
    SUPABASE_STORAGE_BUCKET: str = "stockmind-private"

    TOKEN_ENCRYPTION_KEY: str | None = None

    SHOPIFY_CLIENT_ID: str | None = None
    SHOPIFY_CLIENT_SECRET: str | None = None
    SHOPIFY_API_VERSION: str = "2026-07"

    MAX_UPLOAD_BYTES: int = 4 * 1024 * 1024
    MAX_IMPORT_ROWS: int = 50_000
    EXPORT_LOCAL_DIR: str | None = None

    @property
    def is_test_or_dev(self) -> bool:
        return self.APP_ENV.lower() in {"development", "dev", "test", "local"}

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def has_shopify_credentials(self) -> bool:
        return not is_placeholder(self.SHOPIFY_CLIENT_ID) and not is_placeholder(
            self.SHOPIFY_CLIENT_SECRET
        )

    @property
    def has_supabase_storage(self) -> bool:
        return (
            self.APP_ENV.lower() != "test"
            and not is_placeholder(self.SUPABASE_URL)
            and not is_placeholder(self.SUPABASE_SERVICE_ROLE_KEY)
        )

    def get_effective_database_url(self) -> str:
        """Return sanitized runtime DB URL, prioritizing TEST_DATABASE_URL."""
        for candidate in (
            self.TEST_DATABASE_URL,
            self.POSTGRES_URL,
            self.DATABASE_URL,
            self.POSTGRES_URL_NON_POOLING,
        ):
            if not is_placeholder(candidate):
                return sanitize_database_url(candidate)  # type: ignore[arg-type]

        if self.is_test_or_dev:
            return f"sqlite+pysqlite:///{(_BACKEND_DIR / 'stockmind_dev.db').as_posix()}"

        raise RuntimeError("Database URL is not configured for production environment.")

    def get_migration_database_url(self) -> str:
        """Return direct/session Postgres URL for Alembic migrations."""
        for candidate in (
            self.TEST_DATABASE_URL,
            self.POSTGRES_URL_NON_POOLING,
            self.POSTGRES_URL,
            self.DATABASE_URL,
        ):
            if not is_placeholder(candidate):
                return sanitize_database_url(candidate)  # type: ignore[arg-type]

        if self.is_test_or_dev:
            return f"sqlite+pysqlite:///{(_BACKEND_DIR / 'stockmind_dev.db').as_posix()}"

        raise RuntimeError("Migration database URL is not configured.")

    def get_fernet_key(self) -> str:
        """Return configured Fernet key or safe non-secret dev/test fallback."""
        if not is_placeholder(self.TOKEN_ENCRYPTION_KEY):
            return self.TOKEN_ENCRYPTION_KEY.strip()  # type: ignore[union-attr]
        if self.is_test_or_dev or not is_placeholder(self.TEST_DATABASE_URL):
            return _LOCAL_TEST_FERNET_KEY
        raise RuntimeError("TOKEN_ENCRYPTION_KEY must be configured in production.")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance (respecting TEST_DATABASE_URL env overrides)."""
    if os.getenv("TEST_DATABASE_URL"):
        return Settings(_env_file=None)
    return Settings()


def clear_settings_cache() -> None:
    """Reset cached settings (used in tests after environment adjustments)."""
    get_settings.cache_clear()
