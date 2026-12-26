"""CSV/XLSX template, upload, preview, commit, issues, rejected CSV, and reversal routes."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import WorkspaceContext, get_workspace_context, require_roles
from app.db.models import ImportRowIssue
from app.db.session import get_db
from app.ingestion.service import (
    _get_batch_for_org,
    commit_import_batch,
    create_import_upload,
    generate_rejected_csv,
    preview_import_batch,
    reverse_import_batch,
)
from app.ingestion.templates import build_template_bytes

router = APIRouter(prefix="/imports", tags=["imports"])


class ImportPreviewBody(BaseModel):
    column_mapping: dict[str, str] | None = None
    date_format_preference: str | None = None
    sheet_name: str | None = None


class ImportCommitBody(BaseModel):
    idempotency_key: str = Field(min_length=1, max_length=128)


@router.get("/templates/{dataset_type}")
def download_import_template(
    dataset_type: str,
    format: str = Query(default="csv"),
) -> Response:
    content, filename, content_type = build_template_bytes(dataset_type, format)
    return Response(
        content=content,
        media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_import_file(
    file: UploadFile = File(...),
    dataset_type: str = Form(...),
    sheet_name: str | None = Form(default=None),
    ctx: WorkspaceContext = Depends(require_roles("owner", "planner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    raw_bytes = await file.read()
    batch = create_import_upload(
        db,
        org=ctx.org,
        actor=ctx.user,
        dataset_type=dataset_type,
        filename=file.filename or "upload.csv",
        content=raw_bytes,
        sheet_name=sheet_name,
    )
    return {
        "batch_id": str(batch.id),
        "dataset_type": batch.dataset_type,
        "sheets": batch.sheets_json,
        "selected_sheet": batch.selected_sheet,
        "detected_columns": batch.detected_columns_json,
        "suggested_mapping": batch.column_mapping_json,
        "ambiguous_dates": batch.ambiguous_dates_json,
        "total_rows": batch.total_rows,
    }


@router.post("/{batch_id}/preview")
def preview_import(
    batch_id: uuid.UUID,
    body: ImportPreviewBody,
    ctx: WorkspaceContext = Depends(require_roles("owner", "planner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    batch, evaluated = preview_import_batch(
        db,
        org=ctx.org,
        batch_id=batch_id,
        column_mapping=body.column_mapping,
        date_format_preference=body.date_format_preference,
        sheet_name=body.sheet_name,
    )
    return {
        "batch_id": str(batch.id),
        "status": batch.status,
        "total_rows": evaluated.total_rows,
        "accepted_rows": len(evaluated.accepted_rows),
        "rejected_rows": len(evaluated.issues),
        "duplicate_rows": evaluated.duplicate_rows,
        "proposed_changes": evaluated.proposed_changes,
        "issues": evaluated.issues[:100],
    }


@router.post("/{batch_id}/commit")
def commit_import(
    batch_id: uuid.UUID,
    body: ImportCommitBody,
    ctx: WorkspaceContext = Depends(require_roles("owner", "planner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    batch, job = commit_import_batch(
        db,
        org=ctx.org,
        actor=ctx.user,
        batch_id=batch_id,
        idempotency_key=body.idempotency_key,
    )
    return {
        "batch_id": str(batch.id),
        "job_id": str(job.id),
        "status": batch.status,
        "committed_rows": batch.committed_rows,
        "duplicate_rows": batch.duplicate_rows,
        "rejected_rows": batch.rejected_rows,
    }


@router.get("/{batch_id}/issues")
def list_import_issues(
    batch_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    batch = _get_batch_for_org(db, ctx.org.id, batch_id)
    issues = list(
        db.scalars(
            select(ImportRowIssue)
            .where(ImportRowIssue.batch_id == batch.id, ImportRowIssue.org_id == ctx.org.id)
            .order_by(ImportRowIssue.row_number.asc())
        ).all()
    )
    return {
        "batch_id": str(batch.id),
        "issues": [
            {
                "id": str(i.id),
                "row_number": i.row_number,
                "severity": i.severity,
                "code": i.code,
                "field_name": i.field_name,
                "message": i.message,
                "is_resolved": i.is_resolved,
            }
            for i in issues
        ],
    }


@router.get("/{batch_id}/rejected.csv")
def download_rejected_csv(
    batch_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> Response:
    content, filename = generate_rejected_csv(db, org=ctx.org, batch_id=batch_id)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/{batch_id}/reverse")
def reverse_import(
    batch_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_roles("owner", "planner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    batch = reverse_import_batch(db, org=ctx.org, actor=ctx.user, batch_id=batch_id)
    return {
        "batch_id": str(batch.id),
        "status": batch.status,
        "reversed_at": batch.reversed_at.isoformat() if batch.reversed_at else None,
    }
