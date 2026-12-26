"""Exports, private signed downloads, case-study report, and audit trail endpoints."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.domain_bridge import (
    build_tenant_inventory,
    build_tenant_overview,
    serialize_db_plan,
)
from app.auth import (
    WorkspaceContext,
    get_workspace_context,
    require_export_permission,
)
from app.core.errors import AppError
from app.db.models import AuditEvent, PlanningRun
from app.db.session import get_db
from app.exports.generator import generate_plan_export_bytes
from app.exports.storage import load_export_bytes, persist_and_register_export

router = APIRouter(tags=["exports-and-audit"])


class ExportCreateBody(BaseModel):
    export_type: str
    resource_type: str = "plan"
    resource_id: str


@router.post("/exports")
def create_export(
    body: ExportCreateBody,
    ctx: WorkspaceContext = Depends(require_export_permission),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if body.resource_type in {"plan", "purchase_draft"}:
        try:
            plan_uuid = uuid.UUID(body.resource_id)
        except ValueError as exc:
            raise AppError(422, "VALIDATION_ERROR", "resource_id must be a valid plan UUID.") from exc
        plan = db.get(PlanningRun, plan_uuid)
        if plan is None:
            raise AppError(404, "NOT_FOUND", "Plan not found.")
        if plan.org_id != ctx.org.id:
            raise AppError(403, "TENANT_ACCESS_DENIED", "Plan belongs to another workspace.")
        plan_payload = serialize_db_plan(db, plan)
    elif body.resource_type == "inventory":
        inv = build_tenant_inventory(db, ctx.org, page=1, page_size=500)
        plan_payload = {
            "name": "inventory_snapshot",
            "currency": inv["currency"],
            "status": "snapshot",
            "solver_used": "n/a",
            "budget_minor": None,
            "totals": {"funded_cost_minor": 0},
            "lines": [
                {
                    "sku": it["sku"],
                    "product_name": it["product_name"],
                    "location_code": it["location_code"],
                    "supplier_code": it["supplier_code"],
                    "supplier_name": it["supplier_name"],
                    "available_stock": it["available_stock"],
                    "eligible_inbound": it["eligible_inbound"],
                    "recommended_order_qty": it["recommended_order_qty"],
                    "override_qty": None,
                    "override_reason": "",
                    "pack_size": 1,
                    "moq": 1,
                    "unit_cost_minor": it["unit_cost_minor"],
                    "line_cost_minor": it["line_cost_minor"],
                    "status_flag": it["status_flag"],
                }
                for it in inv["items"]
            ],
        }
    else:
        raise AppError(422, "VALIDATION_ERROR", f"Unsupported resource_type '{body.resource_type}'.")

    payload_bytes, filename, content_type = generate_plan_export_bytes(
        export_type=body.export_type,
        plan_payload=plan_payload,
        workspace_name=ctx.org.name,
    )
    record, download_url = persist_and_register_export(
        db,
        org=ctx.org,
        actor=ctx.user,
        export_type=body.export_type.lower(),
        resource_type=body.resource_type,
        resource_id=body.resource_id,
        filename=filename,
        content_type=content_type,
        payload=payload_bytes,
    )
    return {
        "export_id": str(record.id),
        "filename": record.filename,
        "download_url": download_url,
    }


@router.get("/exports/{export_id}/download")
def download_export(
    export_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_export_permission),
    db: Session = Depends(get_db),
) -> Response:
    record, data = load_export_bytes(db, org=ctx.org, export_id=export_id)
    return Response(
        content=data,
        media_type=record.content_type,
        headers={"Content-Disposition": f'attachment; filename="{record.filename}"'},
    )


@router.get("/reports/case-study")
def get_case_study_report(
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    overview = build_tenant_overview(db, ctx.org)
    latest_plan = db.scalar(
        select(PlanningRun)
        .where(PlanningRun.org_id == ctx.org.id)
        .order_by(PlanningRun.created_at.desc())
    )
    return {
        "workspace": {"id": str(ctx.org.id), "name": ctx.org.name, "currency": ctx.org.currency},
        "overview": overview,
        "latest_plan": serialize_db_plan(db, latest_plan) if latest_plan else None,
    }


@router.get("/audit")
def list_audit_events(
    limit: int = Query(default=100, ge=1, le=500),
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    events = list(
        db.scalars(
            select(AuditEvent)
            .where(AuditEvent.org_id == ctx.org.id)
            .order_by(AuditEvent.created_at.desc())
            .limit(limit)
        ).all()
    )
    return {
        "events": [
            {
                "id": str(ev.id),
                "actor": ev.actor_label,
                "actor_email": ev.actor_label,
                "actor_id": str(ev.actor_user_id) if ev.actor_user_id else None,
                "action": ev.action,
                "resource_type": ev.resource_type,
                "resource_id": ev.resource_id,
                "policy_rule": (ev.details_json or {}).get("policy_rule"),
                "details": ev.details_json,
                "request_id": ev.request_id,
                "created_at": ev.created_at.isoformat(),
            }
            for ev in events
        ]
    }
