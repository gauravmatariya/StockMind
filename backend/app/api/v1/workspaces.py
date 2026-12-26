"""User profile, workspaces, memberships, invitations, and session revocation."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Header, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import (
    AuthContext,
    WorkspaceContext,
    get_current_user,
    get_org_workspace_context,
    require_org_roles,
)
from app.auth.dependencies import _compute_can_export
from app.auth.service import (
    accept_invitation,
    create_invitation,
    create_workspace,
    remove_member,
    revoke_user_sessions,
    update_member,
    update_workspace_settings,
)
from app.core.errors import AppError
from app.db.models import Invitation, Membership, Organisation, Profile
from app.db.session import get_db

router = APIRouter(tags=["workspaces"])


class WorkspaceCreateBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    timezone: str = Field(default="Asia/Kolkata", min_length=1, max_length=64)
    review_interval_days: int = Field(default=7, ge=1, le=90)
    default_unit: str = Field(default="unit", min_length=1, max_length=32)
    first_location_code: str = Field(default="WH-1", min_length=1, max_length=64)
    first_location_name: str = Field(default="Main Warehouse", min_length=1, max_length=200)


class WorkspaceUpdateBody(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    review_interval_days: int | None = Field(default=None, ge=1, le=90)
    service_level_target: float | None = Field(default=None, gt=0.0, lt=1.0)
    two_person_review: bool | None = None
    allow_solo_owner_approval: bool | None = None
    retention_days: int | None = Field(default=None, ge=1, le=3650)
    use_india_holidays: bool | None = None
    planner_can_export: bool | None = None


class MemberUpdateBody(BaseModel):
    role: str | None = None
    can_export: bool | None = None


class InviteCreateBody(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    role: str
    can_export: bool = False
    expires_in_hours: int = Field(default=72, ge=1, le=720)


class InviteAcceptBody(BaseModel):
    token: str = Field(min_length=8)


def _serialize_org(org: Organisation) -> dict[str, Any]:
    return {
        "id": str(org.id),
        "name": org.name,
        "currency": org.currency,
        "timezone": org.timezone,
        "review_interval_days": org.review_interval_days,
        "default_unit": org.default_unit,
        "service_level_target": float(org.service_level_target),
        "two_person_review": org.two_person_review,
        "allow_solo_owner_approval": org.allow_solo_owner_approval,
        "retention_days": org.retention_days,
        "use_india_holidays": org.use_india_holidays,
        "planner_can_export": org.planner_can_export,
    }


@router.get("/me")
def get_me(
    auth: AuthContext = Depends(get_current_user),
    x_workspace_id: str | None = Header(default=None, alias="X-Workspace-Id"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = db.execute(
        select(Organisation, Membership)
        .join(Membership, Membership.org_id == Organisation.id)
        .where(Membership.user_id == auth.user.id, Membership.status == "active")
        .order_by(Membership.created_at.asc())
    ).all()

    workspaces_list = [
        {
            "id": str(org.id),
            "name": org.name,
            "role": m.role,
            "can_export": _compute_can_export(org, m),
        }
        for org, m in rows
    ]

    active_pair: tuple[Organisation, Membership] | None = None
    if x_workspace_id and x_workspace_id.strip():
        try:
            target_id = uuid.UUID(x_workspace_id.strip())
        except ValueError as exc:
            raise AppError(422, "VALIDATION_ERROR", "Invalid X-Workspace-Id UUID.") from exc
        active_pair = next((r for r in rows if r[0].id == target_id), None)
        if active_pair is None:
            raise AppError(
                403,
                "TENANT_ACCESS_DENIED",
                "You do not have active membership in the requested workspace.",
            )
    elif auth.user.primary_org_id is not None:
        active_pair = next((r for r in rows if r[0].id == auth.user.primary_org_id), None)
    if active_pair is None and rows:
        active_pair = rows[0]

    return {
        "user": {
            "id": str(auth.user.id),
            "email": auth.user.email,
            "full_name": auth.user.full_name,
        },
        "active_workspace": _serialize_org(active_pair[0]) if active_pair else None,
        "role": active_pair[1].role if active_pair else None,
        "can_export": (
            _compute_can_export(active_pair[0], active_pair[1]) if active_pair else False
        ),
        "workspaces": workspaces_list,
    }


@router.post("/me/revoke-sessions")
def revoke_sessions(
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    revoked_at = revoke_user_sessions(db, user=auth.user)
    return {"revoked_after": revoked_at.isoformat()}


@router.get("/workspaces")
def list_workspaces(
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = db.execute(
        select(Organisation, Membership)
        .join(Membership, Membership.org_id == Organisation.id)
        .where(Membership.user_id == auth.user.id, Membership.status == "active")
        .order_by(Membership.created_at.asc())
    ).all()
    return {
        "workspaces": [
            {**_serialize_org(org), "role": m.role, "can_export": _compute_can_export(org, m)}
            for org, m in rows
        ]
    }


@router.post("/workspaces", status_code=status.HTTP_201_CREATED)
def create_workspace_endpoint(
    body: WorkspaceCreateBody,
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    org, loc, _ = create_workspace(
        db,
        user=auth.user,
        name=body.name,
        currency=body.currency,
        timezone=body.timezone,
        review_interval_days=body.review_interval_days,
        default_unit=body.default_unit,
        first_location_code=body.first_location_code,
        first_location_name=body.first_location_name,
    )
    return {
        "workspace": _serialize_org(org),
        "default_location": {"id": str(loc.id), "code": loc.code, "name": loc.name},
    }


@router.patch("/workspaces/{org_id}")
def update_workspace_endpoint(
    body: WorkspaceUpdateBody,
    ctx: WorkspaceContext = Depends(require_org_roles("owner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    org = update_workspace_settings(
        db,
        org=ctx.org,
        actor=ctx.user,
        updates=body.model_dump(exclude_unset=True),
    )
    return {"workspace": _serialize_org(org)}


@router.get("/workspaces/{org_id}/members")
def list_workspace_members(
    ctx: WorkspaceContext = Depends(get_org_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    member_rows = db.execute(
        select(Membership, Profile)
        .join(Profile, Profile.id == Membership.user_id)
        .where(Membership.org_id == ctx.org.id, Membership.status != "removed")
        .order_by(Membership.created_at.asc())
    ).all()
    invites = list(
        db.scalars(
            select(Invitation)
            .where(Invitation.org_id == ctx.org.id)
            .order_by(Invitation.created_at.desc())
        ).all()
    )
    return {
        "members": [
            {
                "id": str(m.id),
                "user_id": str(p.id),
                "email": p.email,
                "full_name": p.full_name,
                "role": m.role,
                "can_export": _compute_can_export(ctx.org, m),
                "status": m.status,
                "created_at": m.created_at.isoformat(),
            }
            for m, p in member_rows
        ],
        "invitations": [
            {
                "id": str(inv.id),
                "email": inv.email,
                "role": inv.role,
                "can_export": inv.can_export,
                "expires_at": inv.expires_at.isoformat(),
                "accepted_at": inv.accepted_at.isoformat() if inv.accepted_at else None,
            }
            for inv in invites
        ],
    }


@router.patch("/workspaces/{org_id}/members/{member_id}")
def update_member_endpoint(
    member_id: uuid.UUID,
    body: MemberUpdateBody,
    ctx: WorkspaceContext = Depends(require_org_roles("owner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    m, p = update_member(
        db,
        org=ctx.org,
        actor=ctx.user,
        member_id=member_id,
        role=body.role,
        can_export=body.can_export,
    )
    return {
        "member": {
            "id": str(m.id),
            "user_id": str(p.id),
            "email": p.email,
            "role": m.role,
            "can_export": m.can_export,
            "status": m.status,
        }
    }


@router.delete("/workspaces/{org_id}/members/{member_id}")
def delete_member_endpoint(
    member_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_org_roles("owner")),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    remove_member(db, org=ctx.org, actor=ctx.user, member_id=member_id)
    return {"status": "removed"}


@router.post("/workspaces/{org_id}/invites", status_code=status.HTTP_201_CREATED)
def create_invite_endpoint(
    body: InviteCreateBody,
    ctx: WorkspaceContext = Depends(require_org_roles("owner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    invitation, raw_token = create_invitation(
        db,
        org=ctx.org,
        actor=ctx.user,
        email=body.email,
        role=body.role,
        can_export=body.can_export,
        expires_in_hours=body.expires_in_hours,
    )
    return {
        "invitation_id": str(invitation.id),
        "accept_token": raw_token,
        "expires_at": invitation.expires_at.isoformat(),
    }


@router.post("/invites/accept")
def accept_invite_endpoint(
    body: InviteAcceptBody,
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    org, membership = accept_invitation(db, user=auth.user, raw_token=body.token)
    return {
        "workspace": _serialize_org(org),
        "role": membership.role,
        "can_export": _compute_can_export(org, membership),
    }
