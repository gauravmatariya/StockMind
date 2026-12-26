"""DB-backed durable async job runner with idempotency, leases, and crash recovery."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.db.base import utcnow
from app.db.models import AsyncJob


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def get_job_for_org(db: Session, org_id: uuid.UUID, job_id: uuid.UUID) -> AsyncJob:
    """Fetch an async job enforcing workspace isolation."""
    job = db.get(AsyncJob, job_id)
    if job is None:
        raise AppError(404, "NOT_FOUND", "Async job not found.")
    if job.org_id != org_id:
        raise AppError(403, "TENANT_ACCESS_DENIED", "Async job belongs to another workspace.")
    return job


def enqueue_or_get_job(
    db: Session,
    *,
    org_id: uuid.UUID,
    job_type: str,
    payload: dict[str, Any],
    total_items: int,
    idempotency_key: str | None = None,
    created_by_user_id: uuid.UUID | None = None,
) -> tuple[AsyncJob, bool]:
    """Create a durable job or return existing job matching `(org_id, job_type, idempotency_key)`."""
    if idempotency_key:
        existing = db.scalar(
            select(AsyncJob).where(
                AsyncJob.org_id == org_id,
                AsyncJob.job_type == job_type,
                AsyncJob.idempotency_key == idempotency_key,
            )
        )
        if existing is not None:
            return existing, False

    job = AsyncJob(
        org_id=org_id,
        job_type=job_type,
        status="queued",
        idempotency_key=idempotency_key,
        cursor_offset=0,
        total_items=max(0, total_items),
        progress_pct=0,
        payload_json=payload,
        created_by_user_id=created_by_user_id,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job, True


def acquire_job_lease(
    db: Session,
    *,
    job: AsyncJob,
    worker_id: str,
    lease_seconds: int = 120,
) -> bool:
    """Claim or reclaim lease if job is queued, failed, or previous lease expired."""
    db.refresh(job)
    if job.status in {"completed", "cancelled"}:
        return False

    now = utcnow()
    if (
        job.status == "running"
        and job.lease_expires_at is not None
        and _as_utc(job.lease_expires_at) > now
        and job.lease_owner
        and job.lease_owner != worker_id
    ):
        raise AppError(
            409,
            "CONFLICT_IDEMPOTENCY",
            "Job is currently leased by another active worker.",
        )

    job.status = "running"
    job.lease_owner = worker_id
    job.lease_expires_at = now + timedelta(seconds=lease_seconds)
    if job.started_at is None:
        job.started_at = now
    job.error_message = None
    db.commit()
    db.refresh(job)
    return True


def execute_chunked_job[T](
    db: Session,
    *,
    job: AsyncJob,
    items: Sequence[T],
    process_chunk: Callable[[Session, AsyncJob, Sequence[T]], dict[str, Any] | None],
    worker_id: str = "api-worker",
    chunk_size: int = 10,
    lease_seconds: int = 120,
) -> AsyncJob:
    """Execute job chunks idempotently starting strictly from `job.cursor_offset`."""
    if not acquire_job_lease(db, job=job, worker_id=worker_id, lease_seconds=lease_seconds):
        return job

    total = len(items)
    if job.total_items != total:
        job.total_items = total
        db.commit()

    offset = min(max(0, job.cursor_offset), total)
    try:
        while offset < total:
            db.refresh(job)
            if job.status == "cancelled":
                return job

            end = min(offset + max(1, chunk_size), total)
            chunk = items[offset:end]
            chunk_result = process_chunk(db, job, chunk)
            if chunk_result:
                merged = dict(job.result_json or {})
                merged.update(chunk_result)
                job.result_json = merged

            offset = end
            job.cursor_offset = offset
            job.progress_pct = int(round((offset / total) * 100)) if total > 0 else 100
            job.lease_expires_at = utcnow() + timedelta(seconds=lease_seconds)
            db.commit()

        job.status = "completed"
        job.progress_pct = 100
        job.cursor_offset = total
        job.completed_at = utcnow()
        job.lease_owner = None
        job.lease_expires_at = None
        db.commit()
        db.refresh(job)
        return job
    except Exception as exc:
        db.rollback()
        db.refresh(job)
        job.status = "failed"
        job.error_message = str(exc)[:500]
        job.lease_owner = None
        job.lease_expires_at = None
        db.commit()
        db.refresh(job)
        raise


def cancel_job(db: Session, *, org_id: uuid.UUID, job_id: uuid.UUID) -> AsyncJob:
    """Cancel a queued or running async job."""
    job = get_job_for_org(db, org_id, job_id)
    if job.status == "completed":
        raise AppError(409, "CONFLICT_IDEMPOTENCY", "Completed job cannot be cancelled.")
    job.status = "cancelled"
    job.lease_owner = None
    job.lease_expires_at = None
    db.commit()
    db.refresh(job)
    return job
