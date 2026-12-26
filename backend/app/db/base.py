"""SQLAlchemy 2.0 DeclarativeBase and portable column types."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import JSON, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase

UUID_TYPE = Uuid(as_uuid=True)
JSON_TYPE = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def new_uuid() -> uuid.UUID:
    """Generate a fresh UUID4."""
    return uuid.uuid4()


class Base(DeclarativeBase):
    """Canonical SQLAlchemy 2.0 declarative base."""
