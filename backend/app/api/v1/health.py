"""Liveness and database readiness endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.errors import error_envelope
from app.core.middleware import get_request_id
from app.db.session import get_db

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


@router.get("/ready")
def readiness_check(db: Session = Depends(get_db)):
    """Database readiness check (never leaks connection strings or credentials)."""
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse(
            status_code=503,
            content=error_envelope(
                code="SERVICE_UNAVAILABLE",
                message="Database connection is not ready.",
                request_id=get_request_id(),
                details={},
            ),
        )
    return {"status": "ready", "database": "connected"}
