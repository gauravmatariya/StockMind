"""Shared helper to mark active planning runs stale on operational data mutations."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.middleware import get_request_id
from app.db.models import Alert, AuditEvent, PlanningRun, ReviewDecision


def mark_active_plans_stale(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
    actor_label: str,
    reason: str,
) -> list[uuid.UUID]:
    """Mark approved or in-review plans stale without altering historical approval lines."""
    plans = list(
        db.scalars(
            select(PlanningRun).where(
                PlanningRun.org_id == org_id,
                PlanningRun.status.in_(["approved", "in_review"]),
            )
        ).all()
    )
    marked_ids: list[uuid.UUID] = []
    for plan in plans:
        prior_status = plan.status
        plan.status = "stale"
        plan.stale_reason = reason
        plan.version += 1
        marked_ids.append(plan.id)

        db.add(
            ReviewDecision(
                org_id=org_id,
                plan_id=plan.id,
                plan_version=plan.version,
                decision="marked_stale",
                actor_user_id=actor_user_id,
                policy_rule="operational_data_mutation",
                comment=reason,
            )
        )
        db.add(
            Alert(
                org_id=org_id,
                alert_type="stale_plan",
                severity="warning",
                reference_type="planning_run",
                reference_id=str(plan.id),
                title=f"Plan '{plan.name}' marked stale",
                message=f"Previously {prior_status} plan marked stale: {reason}",
            )
        )
        db.add(
            AuditEvent(
                org_id=org_id,
                actor_user_id=actor_user_id,
                actor_label=actor_label,
                action="plan_marked_stale",
                resource_type="planning_run",
                resource_id=str(plan.id),
                details_json={"prior_status": prior_status, "reason": reason},
                request_id=get_request_id(),
            )
        )
    return marked_ids
