"""Private export storage via Supabase Storage (or isolated local directory in tests)."""

from __future__ import annotations

import tempfile
import uuid
from datetime import timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from app.auth.service import record_audit_event
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.base import utcnow
from app.db.models import ExportRecord, Organisation, Profile


def _local_export_dir() -> Path:
    settings = get_settings()
    base = (
        Path(settings.EXPORT_LOCAL_DIR)
        if settings.EXPORT_LOCAL_DIR
        else Path(tempfile.gettempdir()) / "stockmind_exports"
    )
    base.mkdir(parents=True, exist_ok=True)
    return base


def persist_and_register_export(
    db: Session,
    *,
    org: Organisation,
    actor: Profile,
    export_type: str,
    resource_type: str,
    resource_id: str,
    filename: str,
    content_type: str,
    payload: bytes,
) -> tuple[ExportRecord, str]:
    """Store export bytes in private storage and return `(ExportRecord, download_url)`."""
    settings = get_settings()
    export_id = uuid.uuid4()
    storage_path = f"{org.id}/{export_id}/{filename}"
    storage_backend = "local"
    download_url = f"/api/v1/exports/{export_id}/download"

    if settings.has_supabase_storage:
        try:
            from supabase import create_client

            client = create_client(
                settings.SUPABASE_URL,  # type: ignore[arg-type]
                settings.SUPABASE_SERVICE_ROLE_KEY,  # type: ignore[arg-type]
            )
            bucket = settings.SUPABASE_STORAGE_BUCKET
            client.storage.from_(bucket).upload(
                path=storage_path,
                file=payload,
                file_options={"content-type": content_type, "upsert": "true"},
            )
            signed = client.storage.from_(bucket).create_signed_url(storage_path, 300)
            signed_url = signed.get("signedURL") or signed.get("signedUrl")
            storage_backend = "supabase"
            if signed_url:
                download_url = signed_url
        except Exception:
            # Always keep deterministic fallback path if private bucket isn't provisioned yet
            storage_backend = "local"

    if storage_backend == "local":
        dest = _local_export_dir() / str(org.id)
        dest.mkdir(parents=True, exist_ok=True)
        local_file = dest / f"{export_id}_{filename}"
        local_file.write_bytes(payload)
        storage_path = str(local_file)

    record = ExportRecord(
        id=export_id,
        org_id=org.id,
        export_type=export_type,
        resource_type=resource_type,
        resource_id=resource_id,
        filename=filename,
        content_type=content_type,
        storage_backend=storage_backend,
        storage_path=storage_path,
        byte_size=len(payload),
        created_by_user_id=actor.id,
        expires_at=utcnow() + timedelta(hours=24),
    )
    db.add(record)
    record_audit_event(
        db,
        org_id=org.id,
        actor_user_id=actor.id,
        actor_label=actor.email,
        action="export_generated",
        resource_type=resource_type,
        resource_id=resource_id,
        details={"export_id": str(export_id), "export_type": export_type, "bytes": len(payload)},
    )
    db.commit()
    db.refresh(record)
    return record, download_url


def load_export_bytes(
    db: Session,
    *,
    org: Organisation,
    export_id: uuid.UUID,
) -> tuple[ExportRecord, bytes]:
    """Load stored export bytes enforcing workspace ownership."""
    record = db.get(ExportRecord, export_id)
    if record is None:
        raise AppError(404, "NOT_FOUND", "Export record not found.")
    if record.org_id != org.id:
        raise AppError(403, "TENANT_ACCESS_DENIED", "Export belongs to another workspace.")

    if record.storage_backend == "supabase":
        settings = get_settings()
        from supabase import create_client

        client = create_client(
            settings.SUPABASE_URL,  # type: ignore[arg-type]
            settings.SUPABASE_SERVICE_ROLE_KEY,  # type: ignore[arg-type]
        )
        data = client.storage.from_(settings.SUPABASE_STORAGE_BUCKET).download(record.storage_path)
        return record, data

    path = Path(record.storage_path)
    if not path.is_file():
        raise AppError(404, "NOT_FOUND", "Export file has expired or is missing.")
    return record, path.read_bytes()
