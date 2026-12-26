"""Tenant overview, inventory grid, SKU projection, and alerts endpoints."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.domain_bridge import (
    build_tenant_inventory,
    build_tenant_overview,
    build_tenant_sku_projection,
)
from app.auth import WorkspaceContext, get_workspace_context
from app.core.errors import AppError
from app.db.base import utcnow
from app.db.models import Alert
from app.db.session import get_db

router = APIRouter(tags=["inventory-and-alerts"])


@router.get("/overview")
def get_overview(
    location_code: str | None = Query(default=None),
    supplier_code: str | None = Query(default=None),
    category: str | None = Query(default=None),
    status: str | None = Query(default=None),
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return build_tenant_overview(
        db,
        ctx.org,
        location_code=location_code,
        supplier_code=supplier_code,
        category=category,
        status=status,
    )


@router.get("/inventory")
def get_inventory(
    search: str | None = Query(default=None),
    location_code: str | None = Query(default=None),
    supplier_code: str | None = Query(default=None),
    category: str | None = Query(default=None),
    status: str | None = Query(default=None),
    sort_by: str = Query(default="days_to_shortage"),
    sort_dir: str = Query(default="asc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return build_tenant_inventory(
        db,
        ctx.org,
        search=search,
        location_code=location_code,
        supplier_code=supplier_code,
        category=category,
        status=status,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        page_size=page_size,
    )


@router.get("/inventory/{sku}/projection")
def get_sku_projection(
    sku: str,
    location_code: str | None = Query(default=None),
    horizon_days: int = Query(default=30, ge=1, le=90),
    granularity: str = Query(default="daily"),
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return build_tenant_sku_projection(
        db,
        ctx.org,
        sku,
        location_code=location_code,
        horizon_days=horizon_days,
        granularity=granularity,
    )


@router.get("/alerts")
def list_alerts(
    status: str | None = Query(default=None),
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    q = select(Alert).where(Alert.org_id == ctx.org.id)
    if status:
        q = q.where(Alert.status == status)
    alerts = list(db.scalars(q.order_by(Alert.created_at.desc()).limit(200)).all())
    return {
        "alerts": [
            {
                "id": str(a.id),
                "alert_type": a.alert_type,
                "severity": a.severity,
                "title": a.title,
                "message": a.message,
                "status": a.status,
                "sku": a.reference_id if a.reference_type == "product" else None,
                "location_code": None,
                "supplier_code": a.reference_id if a.reference_type == "supplier" else None,
                "reference_type": a.reference_type,
                "reference_id": a.reference_id,
                "acknowledged_at": a.acknowledged_at.isoformat() if a.acknowledged_at else None,
                "acknowledged_by": str(a.acknowledged_by_user_id)
                if a.acknowledged_by_user_id
                else None,
                "created_at": a.created_at.isoformat(),
            }
            for a in alerts
        ]
    }


@router.post("/alerts/{alert_id}/ack")
def acknowledge_alert(
    alert_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise AppError(404, "NOT_FOUND", "Alert not found.")
    if alert.org_id != ctx.org.id:
        raise AppError(403, "TENANT_ACCESS_DENIED", "Alert belongs to another workspace.")
    alert.status = "acknowledged"
    alert.acknowledged_by_user_id = ctx.user.id
    alert.acknowledged_at = utcnow()
    db.commit()
    db.refresh(alert)
    return {"id": str(alert.id), "status": alert.status}
