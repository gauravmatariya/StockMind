"""Purchase plans, line overrides, scenario simulation, and approval state machine."""

from __future__ import annotations

import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.domain_bridge import (
    _build_replenishment_inputs,
    compute_data_readiness,
    serialize_db_plan,
)
from app.auth import WorkspaceContext, get_workspace_context, require_roles
from app.auth.service import record_audit_event
from app.contracts import ConstrainedPlanInput, RecommendationStatus
from app.core.errors import AppError
from app.db.base import utcnow
from app.db.models import (
    ForecastRun,
    PlanningRun,
    PurchaseDraft,
    RecommendationLine,
    ReviewDecision,
)
from app.db.session import get_db
from app.domain.exceptions import StockMindDomainError
from app.optimization.planner import optimize_purchase_plan

router = APIRouter(prefix="/plans", tags=["plans"])


class PlanCreateBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    budget_minor: int | None = Field(default=None, ge=0)
    location_codes: list[str] | None = None
    service_target: float = Field(default=0.95, gt=0.0, lt=1.0)
    promo_uplift_pct: float = 0.0
    supplier_delay_days: int = Field(default=0, ge=0)
    delayed_supplier_code: str | None = None
    lead_time_multiplier: float = Field(default=1.0, gt=0.0)
    is_baseline: bool = True


class LineOverrideBody(BaseModel):
    expected_version: int = Field(ge=1)
    override_qty: Decimal = Field(ge=0)
    override_reason: str = Field(min_length=1, max_length=500)


class PlanScenarioBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    budget_minor: int | None = Field(default=None, ge=0)
    service_target: float = Field(default=0.95, gt=0.0, lt=1.0)
    promo_uplift_pct: float = 0.0
    supplier_delay_days: int = Field(default=0, ge=0)
    delayed_supplier_code: str | None = None
    lead_time_multiplier: float = Field(default=1.0, gt=0.0)


class PlanTransitionBody(BaseModel):
    expected_version: int = Field(ge=1)
    comment: str | None = None


def _get_plan_for_org(db: Session, org_id: uuid.UUID, plan_id: uuid.UUID) -> PlanningRun:
    plan = db.get(PlanningRun, plan_id)
    if plan is None:
        raise AppError(404, "NOT_FOUND", "Planning run not found.")
    if plan.org_id != org_id:
        raise AppError(403, "TENANT_ACCESS_DENIED", "Planning run belongs to another workspace.")
    return plan


def _create_and_persist_plan(
    db: Session,
    *,
    ctx: WorkspaceContext,
    name: str,
    budget_minor: int | None,
    location_codes: list[str] | None,
    service_target: float,
    promo_uplift_pct: float,
    supplier_delay_days: int,
    delayed_supplier_code: str | None,
    lead_time_multiplier: float,
    is_baseline: bool,
    parent_plan_id: uuid.UUID | None = None,
) -> PlanningRun:
    items, sup_policies, meta_map, _today = _build_replenishment_inputs(
        db,
        ctx.org,
        location_codes=location_codes,
        service_target=service_target,
        promo_uplift_pct=promo_uplift_pct,
        supplier_delay_days=supplier_delay_days,
        delayed_supplier_code=delayed_supplier_code,
        lead_time_multiplier=lead_time_multiplier,
    )
    try:
        res = optimize_purchase_plan(
            ConstrainedPlanInput(
                currency=ctx.org.currency,
                budget_minor=budget_minor,
                items=items,
                suppliers=sup_policies,
            ),
            use_india_holidays=ctx.org.use_india_holidays,
        )
    except StockMindDomainError as exc:
        raise AppError(422, exc.code, str(exc)) from exc

    latest_fc = db.scalar(
        select(ForecastRun.id)
        .where(ForecastRun.org_id == ctx.org.id, ForecastRun.status == "completed")
        .order_by(ForecastRun.created_at.desc())
    )

    plan = PlanningRun(
        org_id=ctx.org.id,
        parent_plan_id=parent_plan_id,
        forecast_run_id=latest_fc,
        name=name,
        version=1,
        currency=res.currency,
        budget_minor=res.budget_minor,
        status="draft",
        is_baseline=is_baseline,
        solver_used=res.solver_used,
        is_feasible=res.is_feasible,
        infeasibility_reason=res.infeasibility_reason,
        unconstrained_cost_minor=res.total_unconstrained_cost_minor,
        funded_cost_minor=res.total_funded_cost_minor,
        remaining_budget_minor=res.remaining_budget_minor,
        scenario_inputs_json={
            "service_target": service_target,
            "promo_uplift_pct": promo_uplift_pct,
            "supplier_delay_days": supplier_delay_days,
            "delayed_supplier_code": delayed_supplier_code,
            "lead_time_multiplier": lead_time_multiplier,
            "location_codes": location_codes or [],
        },
        created_by_user_id=ctx.user.id,
    )
    db.add(plan)
    db.flush()

    for ln in res.lines:
        meta = meta_map[(ln.sku, ln.location_code)]
        db.add(
            RecommendationLine(
                org_id=ctx.org.id,
                plan_id=plan.id,
                product_id=meta["product"].id,
                location_id=meta["location"].id,
                supplier_id=meta["supplier"].id if meta["supplier"] else None,
                available_stock=ln.available_stock,
                eligible_inbound=ln.eligible_inbound,
                later_inbound=ln.later_inbound,
                horizon_days=ln.horizon_days,
                target_stock=ln.target_stock,
                raw_need=ln.raw_need_base,
                unconstrained_order_qty=ln.unconstrained_order_qty,
                recommended_order_qty=ln.recommended_order_qty,
                pack_size=ln.pack_size_units,
                moq=ln.moq_units,
                unit_cost_minor=ln.unit_cost_minor,
                line_cost_minor=ln.line_cost_minor,
                stock_cover_days=(
                    Decimal(str(round(ln.stock_cover_days, 2)))
                    if ln.stock_cover_days is not None
                    else None
                ),
                earliest_shortfall_date=ln.earliest_shortfall_date,
                uncovered_units=ln.uncovered_units,
                latest_order_date=ln.latest_feasible_order_date,
                status_flag=ln.status_flag.value,
                priority_score=Decimal(str(round(ln.priority_score, 4))),
                explanation_json=ln.explanation,
            )
        )

    record_audit_event(
        db,
        org_id=ctx.org.id,
        actor_user_id=ctx.user.id,
        actor_label=ctx.user.email,
        action="plan_created",
        resource_type="planning_run",
        resource_id=str(plan.id),
        details={"name": plan.name, "solver_used": plan.solver_used, "lines": len(res.lines)},
    )
    db.commit()
    db.refresh(plan)
    return plan


@router.get("")
def list_plans(
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    plans = list(
        db.scalars(
            select(PlanningRun)
            .where(PlanningRun.org_id == ctx.org.id)
            .order_by(PlanningRun.created_at.desc())
        ).all()
    )
    return {
        "plans": [
            {
                "id": str(p.id),
                "version": p.version,
                "name": p.name,
                "currency": p.currency,
                "budget_minor": p.budget_minor,
                "funded_cost_minor": p.funded_cost_minor,
                "status": p.status,
                "is_baseline": p.is_baseline,
                "solver_used": p.solver_used,
                "created_at": p.created_at.isoformat(),
            }
            for p in plans
        ]
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_plan(
    body: PlanCreateBody,
    ctx: WorkspaceContext = Depends(require_roles("owner", "planner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    plan = _create_and_persist_plan(
        db,
        ctx=ctx,
        name=body.name,
        budget_minor=body.budget_minor,
        location_codes=body.location_codes,
        service_target=body.service_target,
        promo_uplift_pct=body.promo_uplift_pct,
        supplier_delay_days=body.supplier_delay_days,
        delayed_supplier_code=body.delayed_supplier_code,
        lead_time_multiplier=body.lead_time_multiplier,
        is_baseline=body.is_baseline,
    )
    return {"plan": serialize_db_plan(db, plan)}


@router.get("/{plan_id}")
def get_plan(
    plan_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    plan = _get_plan_for_org(db, ctx.org.id, plan_id)
    return serialize_db_plan(db, plan)


@router.patch("/{plan_id}/lines/{line_id}")
def override_plan_line(
    plan_id: uuid.UUID,
    line_id: uuid.UUID,
    body: LineOverrideBody,
    ctx: WorkspaceContext = Depends(require_roles("owner", "planner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    plan = _get_plan_for_org(db, ctx.org.id, plan_id)
    if body.expected_version != plan.version:
        raise AppError(
            409,
            "CONFLICT_VERSION_MISMATCH",
            f"Plan version {body.expected_version} is stale; latest version is {plan.version}.",
            details={"expected_version": body.expected_version, "current_version": plan.version},
        )
    if plan.status not in {"draft", "rejected"}:
        raise AppError(
            409,
            "STALE_APPROVAL_REQUIRED",
            f"Cannot edit line while plan status is '{plan.status}'.",
        )
    if not body.override_reason.strip():
        raise AppError(422, "VALIDATION_ERROR", "override_reason is required for line overrides.")

    rec = db.get(RecommendationLine, line_id)
    if rec is None or rec.plan_id != plan.id or rec.org_id != ctx.org.id:
        raise AppError(404, "NOT_FOUND", "Recommendation line not found.")

    rec.override_qty = body.override_qty
    rec.override_reason = body.override_reason.strip()
    if rec.unit_cost_minor is not None:
        rec.line_cost_minor = int(
            (body.override_qty * Decimal(rec.unit_cost_minor)).to_integral_value(
                rounding=ROUND_HALF_UP
            )
        )
    else:
        rec.line_cost_minor = 0

    all_lines = list(
        db.scalars(
            select(RecommendationLine).where(RecommendationLine.plan_id == plan.id)
        ).all()
    )
    plan.funded_cost_minor = sum(ln.line_cost_minor for ln in all_lines)
    if plan.budget_minor is not None:
        plan.remaining_budget_minor = plan.budget_minor - plan.funded_cost_minor
    plan.version += 1

    record_audit_event(
        db,
        org_id=ctx.org.id,
        actor_user_id=ctx.user.id,
        actor_label=ctx.user.email,
        action="plan_line_overridden",
        resource_type="recommendation_line",
        resource_id=str(rec.id),
        details={
            "plan_id": str(plan.id),
            "override_qty": str(rec.override_qty),
            "reason": rec.override_reason,
            "version": plan.version,
        },
    )
    db.commit()
    db.refresh(plan)
    return {"plan": serialize_db_plan(db, plan)}


@router.post("/{plan_id}/scenarios", status_code=status.HTTP_201_CREATED)
def create_plan_scenario(
    plan_id: uuid.UUID,
    body: PlanScenarioBody,
    ctx: WorkspaceContext = Depends(require_roles("owner", "planner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    base_plan = _get_plan_for_org(db, ctx.org.id, plan_id)
    loc_codes = (base_plan.scenario_inputs_json or {}).get("location_codes") or None
    scenario_plan = _create_and_persist_plan(
        db,
        ctx=ctx,
        name=body.name,
        budget_minor=body.budget_minor,
        location_codes=loc_codes,
        service_target=body.service_target,
        promo_uplift_pct=body.promo_uplift_pct,
        supplier_delay_days=body.supplier_delay_days,
        delayed_supplier_code=body.delayed_supplier_code,
        lead_time_multiplier=body.lead_time_multiplier,
        is_baseline=False,
        parent_plan_id=base_plan.id,
    )

    base_data = serialize_db_plan(db, base_plan)
    scen_data = serialize_db_plan(db, scenario_plan)
    base_lines = {(ln["sku"], ln["location_code"]): ln for ln in base_data["lines"]}
    qty_deltas = []
    for ln in scen_data["lines"]:
        b_ln = base_lines.get((ln["sku"], ln["location_code"]))
        b_qty = Decimal(b_ln["recommended_order_qty"]) if b_ln else Decimal("0")
        s_qty = Decimal(ln["recommended_order_qty"])
        if b_qty != s_qty:
            qty_deltas.append(
                {
                    "sku": ln["sku"],
                    "location_code": ln["location_code"],
                    "baseline_qty": str(b_qty),
                    "scenario_qty": str(s_qty),
                    "delta_qty": str(s_qty - b_qty),
                }
            )

    return {
        "scenario_plan": scen_data,
        "diff": {
            "qty_deltas": qty_deltas,
            "cash_delta_minor": (
                scenario_plan.funded_cost_minor - base_plan.funded_cost_minor
            ),
            "risk_delta_skus": (
                scen_data["totals"]["expedite_lines"] - base_data["totals"]["expedite_lines"]
            ),
        },
    }


def _check_version(plan: PlanningRun, expected_version: int) -> None:
    if expected_version != plan.version:
        raise AppError(
            409,
            "CONFLICT_VERSION_MISMATCH",
            f"Plan version {expected_version} is stale; latest version is {plan.version}.",
            details={"expected_version": expected_version, "current_version": plan.version},
        )


@router.post("/{plan_id}/submit")
def submit_plan(
    plan_id: uuid.UUID,
    body: PlanTransitionBody,
    ctx: WorkspaceContext = Depends(require_roles("owner", "planner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    plan = _get_plan_for_org(db, ctx.org.id, plan_id)
    _check_version(plan, body.expected_version)
    if plan.status not in {"draft", "rejected"}:
        raise AppError(
            409,
            "CONFLICT_VERSION_MISMATCH",
            f"Cannot submit plan in status '{plan.status}'.",
        )
    plan.status = "in_review"
    plan.submitted_by_user_id = ctx.user.id
    plan.version += 1
    db.add(
        ReviewDecision(
            org_id=ctx.org.id,
            plan_id=plan.id,
            plan_version=plan.version,
            decision="submitted",
            actor_user_id=ctx.user.id,
            policy_rule="submission",
            comment=body.comment,
        )
    )
    record_audit_event(
        db,
        org_id=ctx.org.id,
        actor_user_id=ctx.user.id,
        actor_label=ctx.user.email,
        action="plan_submitted",
        resource_type="planning_run",
        resource_id=str(plan.id),
        details={"version": plan.version},
    )
    db.commit()
    db.refresh(plan)
    return {"plan": serialize_db_plan(db, plan)}


@router.post("/{plan_id}/approve")
def approve_plan(
    plan_id: uuid.UUID,
    body: PlanTransitionBody,
    ctx: WorkspaceContext = Depends(require_roles("owner", "approver")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    plan = _get_plan_for_org(db, ctx.org.id, plan_id)
    _check_version(plan, body.expected_version)

    if plan.status == "stale":
        raise AppError(
            409,
            "STALE_APPROVAL_REQUIRED",
            "Plan is stale because underlying stock or PO data changed; reopen or re-run before approving.",
        )
    if plan.status != "in_review":
        raise AppError(
            409,
            "CONFLICT_VERSION_MISMATCH",
            f"Plan must be 'in_review' before approval (current status: '{plan.status}').",
        )

    readiness = compute_data_readiness(db, ctx.org)
    if not readiness["has_stock_snapshot"]:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "Cannot approve purchase plan without a committed stock snapshot.",
            details={"blocking_reasons": readiness["blocking_reasons"]},
        )

    lines = list(
        db.scalars(
            select(RecommendationLine).where(RecommendationLine.plan_id == plan.id)
        ).all()
    )
    has_missing_cost_line = any(
        ln.status_flag == RecommendationStatus.BLOCKED_MISSING_COST.value
        or (Decimal(ln.raw_need) > 0 and ln.unit_cost_minor is None)
        for ln in lines
    )
    if has_missing_cost_line or not readiness["has_supplier_costs"]:
        raise AppError(
            422,
            "MISSING_PURCHASE_COST",
            "Cannot approve purchase plan while SKUs are missing supplier unit_cost_minor.",
            details={"blocking_reasons": readiness["blocking_reasons"]},
        )

    same_author = ctx.user.id in {plan.created_by_user_id, plan.submitted_by_user_id}
    if ctx.org.two_person_review:
        if same_author:
            raise AppError(
                403,
                "TWO_PERSON_REVIEW_REQUIRED",
                "Two-person review is required; plan creator/submitter cannot approve this version.",
            )
        policy_rule = "two_person_review"
    else:
        if same_author:
            if ctx.org.allow_solo_owner_approval and ctx.role == "owner":
                policy_rule = "solo_owner_approval"
            else:
                raise AppError(
                    403,
                    "TWO_PERSON_REVIEW_REQUIRED",
                    "Solo self-approval is not permitted for this role or workspace.",
                )
        else:
            policy_rule = "two_person_review"

    plan.status = "approved"
    plan.approved_by_user_id = ctx.user.id
    plan.approved_at = utcnow()
    plan.version += 1

    db.add(
        ReviewDecision(
            org_id=ctx.org.id,
            plan_id=plan.id,
            plan_version=plan.version,
            decision="approved",
            actor_user_id=ctx.user.id,
            policy_rule=policy_rule,
            comment=body.comment,
        )
    )

    # Materialize supplier-location purchase drafts for funded lines
    grouped_drafts: dict[tuple[uuid.UUID, uuid.UUID], list[RecommendationLine]] = {}
    for ln in lines:
        qty = Decimal(ln.override_qty if ln.override_qty is not None else ln.recommended_order_qty)
        if qty > 0 and ln.supplier_id is not None:
            grouped_drafts.setdefault((ln.supplier_id, ln.location_id), []).append(ln)

    for idx, ((sup_id, loc_id), grp_lines) in enumerate(grouped_drafts.items(), start=1):
        draft_no = f"DRAFT-{str(plan.id)[:8].upper()}-V{plan.version}-{idx}"
        db.add(
            PurchaseDraft(
                org_id=ctx.org.id,
                plan_id=plan.id,
                supplier_id=sup_id,
                location_id=loc_id,
                draft_number=draft_no,
                currency=plan.currency,
                total_cost_minor=sum(ln.line_cost_minor for ln in grp_lines),
                status="approved",
                lines_json=[
                    {
                        "line_id": str(ln.id),
                        "product_id": str(ln.product_id),
                        "qty": str(
                            ln.override_qty
                            if ln.override_qty is not None
                            else ln.recommended_order_qty
                        ),
                        "line_cost_minor": ln.line_cost_minor,
                    }
                    for ln in grp_lines
                ],
            )
        )

    record_audit_event(
        db,
        org_id=ctx.org.id,
        actor_user_id=ctx.user.id,
        actor_label=ctx.user.email,
        action="plan_approved",
        resource_type="planning_run",
        resource_id=str(plan.id),
        details={"version": plan.version, "policy_rule": policy_rule},
    )
    db.commit()
    db.refresh(plan)
    return {"plan": serialize_db_plan(db, plan)}


@router.post("/{plan_id}/reject")
def reject_plan(
    plan_id: uuid.UUID,
    body: PlanTransitionBody,
    ctx: WorkspaceContext = Depends(require_roles("owner", "approver")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    plan = _get_plan_for_org(db, ctx.org.id, plan_id)
    _check_version(plan, body.expected_version)
    if plan.status != "in_review":
        raise AppError(
            409,
            "CONFLICT_VERSION_MISMATCH",
            f"Only 'in_review' plans can be rejected (current: '{plan.status}').",
        )
    plan.status = "rejected"
    plan.version += 1
    db.add(
        ReviewDecision(
            org_id=ctx.org.id,
            plan_id=plan.id,
            plan_version=plan.version,
            decision="rejected",
            actor_user_id=ctx.user.id,
            policy_rule="review_rejection",
            comment=body.comment,
        )
    )
    record_audit_event(
        db,
        org_id=ctx.org.id,
        actor_user_id=ctx.user.id,
        actor_label=ctx.user.email,
        action="plan_rejected",
        resource_type="planning_run",
        resource_id=str(plan.id),
        details={"version": plan.version, "comment": body.comment},
    )
    db.commit()
    db.refresh(plan)
    return {"plan": serialize_db_plan(db, plan)}


@router.post("/{plan_id}/reopen")
def reopen_plan(
    plan_id: uuid.UUID,
    body: PlanTransitionBody,
    ctx: WorkspaceContext = Depends(require_roles("owner", "approver")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    plan = _get_plan_for_org(db, ctx.org.id, plan_id)
    _check_version(plan, body.expected_version)
    if plan.status not in {"approved", "rejected", "stale"}:
        raise AppError(
            409,
            "CONFLICT_VERSION_MISMATCH",
            f"Cannot reopen plan in status '{plan.status}'.",
        )
    plan.status = "draft"
    plan.stale_reason = None
    plan.version += 1
    db.add(
        ReviewDecision(
            org_id=ctx.org.id,
            plan_id=plan.id,
            plan_version=plan.version,
            decision="reopened",
            actor_user_id=ctx.user.id,
            policy_rule="reopen",
            comment=body.comment,
        )
    )
    record_audit_event(
        db,
        org_id=ctx.org.id,
        actor_user_id=ctx.user.id,
        actor_label=ctx.user.email,
        action="plan_reopened",
        resource_type="planning_run",
        resource_id=str(plan.id),
        details={"version": plan.version},
    )
    db.commit()
    db.refresh(plan)
    return {"plan": serialize_db_plan(db, plan)}
