"""Tenant membership resolution, revocation enforcement, and RBAC guards."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Depends, Header
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.jwt import TokenClaims, verify_bearer_token
from app.core.errors import AppError
from app.db.models import Membership, Organisation, Profile
from app.db.session import get_db


@dataclass(slots=True)
class AuthContext:
    user: Profile
    claims: TokenClaims


@dataclass(slots=True)
class WorkspaceContext:
    user: Profile
    org: Organisation
    membership: Membership
    claims: TokenClaims
    role: str
    can_export: bool


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def get_current_user(
    claims: TokenClaims = Depends(verify_bearer_token),
    db: Session = Depends(get_db),
) -> AuthContext:
    """Load or auto-provision Profile and enforce session revocation checks."""
    profile = db.get(Profile, claims.sub)
    if profile is None:
        email = (claims.email or f"{claims.sub}@stockmind.local").strip().lower()
        existing_by_email = db.scalar(select(Profile).where(Profile.email == email))
        if existing_by_email is not None:
            profile = existing_by_email
        else:
            profile = Profile(
                id=claims.sub,
                email=email,
                full_name=claims.full_name or "",
            )
            db.add(profile)
            db.commit()
            db.refresh(profile)

    if profile.auth_revoked_after is not None:
        revoked_after = _as_utc(profile.auth_revoked_after)
        if claims.iat is None:
            raise AppError(401, "TOKEN_REVOKED", "Session token has been revoked.")
        token_iat = datetime.fromtimestamp(claims.iat, tz=UTC)
        if token_iat <= revoked_after:
            raise AppError(401, "TOKEN_REVOKED", "Session token has been revoked.")

    return AuthContext(user=profile, claims=claims)


def _compute_can_export(org: Organisation, membership: Membership) -> bool:
    if membership.role in {"owner", "approver"}:
        return True
    if membership.role == "planner":
        return bool(org.planner_can_export)
    if membership.role == "viewer":
        return bool(membership.can_export)
    return False


def resolve_workspace_membership(
    db: Session,
    user: Profile,
    workspace_id: uuid.UUID | None,
) -> tuple[Organisation, Membership]:
    """Resolve active organisation membership or raise 403 TENANT_ACCESS_DENIED."""
    if workspace_id is not None:
        row = db.execute(
            select(Organisation, Membership)
            .join(Membership, Membership.org_id == Organisation.id)
            .where(
                Membership.org_id == workspace_id,
                Membership.user_id == user.id,
                Membership.status == "active",
            )
        ).first()
        if row is None:
            raise AppError(
                403,
                "TENANT_ACCESS_DENIED",
                "You do not have active membership in the requested workspace.",
            )
        return row[0], row[1]

    if user.primary_org_id is not None:
        row = db.execute(
            select(Organisation, Membership)
            .join(Membership, Membership.org_id == Organisation.id)
            .where(
                Membership.org_id == user.primary_org_id,
                Membership.user_id == user.id,
                Membership.status == "active",
            )
        ).first()
        if row is not None:
            return row[0], row[1]

    row = db.execute(
        select(Organisation, Membership)
        .join(Membership, Membership.org_id == Organisation.id)
        .where(
            Membership.user_id == user.id,
            Membership.status == "active",
        )
        .order_by(Membership.created_at.asc())
    ).first()
    if row is None:
        raise AppError(
            403,
            "TENANT_ACCESS_DENIED",
            "No active workspace membership found for this user.",
        )
    return row[0], row[1]


def get_workspace_context(
    auth: AuthContext = Depends(get_current_user),
    x_workspace_id: str | None = Header(default=None, alias="X-Workspace-Id"),
    db: Session = Depends(get_db),
) -> WorkspaceContext:
    """Resolve active workspace from X-Workspace-Id header or user's primary workspace."""
    workspace_uuid: uuid.UUID | None = None
    if x_workspace_id is not None and x_workspace_id.strip():
        try:
            workspace_uuid = uuid.UUID(x_workspace_id.strip())
        except ValueError as exc:
            raise AppError(
                422, "VALIDATION_ERROR", "X-Workspace-Id header must be a valid UUID."
            ) from exc

    org, membership = resolve_workspace_membership(db, auth.user, workspace_uuid)
    return WorkspaceContext(
        user=auth.user,
        org=org,
        membership=membership,
        claims=auth.claims,
        role=membership.role,
        can_export=_compute_can_export(org, membership),
    )


def get_org_workspace_context(
    org_id: uuid.UUID,
    auth: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WorkspaceContext:
    """Resolve active workspace specifically for `{org_id}` path-scoped endpoints."""
    org, membership = resolve_workspace_membership(db, auth.user, org_id)
    return WorkspaceContext(
        user=auth.user,
        org=org,
        membership=membership,
        claims=auth.claims,
        role=membership.role,
        can_export=_compute_can_export(org, membership),
    )


def require_roles(*allowed_roles: str) -> Callable[[WorkspaceContext], WorkspaceContext]:
    """Dependency enforcing role membership on header-scoped workspace routes."""
    allowed = frozenset(allowed_roles)

    def _dependency(ctx: WorkspaceContext = Depends(get_workspace_context)) -> WorkspaceContext:
        if ctx.role not in allowed:
            raise AppError(
                403,
                "FORBIDDEN_ROLE",
                f"Role '{ctx.role}' is not authorized to perform this action.",
            )
        return ctx

    return _dependency


def require_org_roles(*allowed_roles: str) -> Callable[[WorkspaceContext], WorkspaceContext]:
    """Dependency enforcing role membership on `{org_id}` path-scoped routes."""
    allowed = frozenset(allowed_roles)

    def _dependency(
        ctx: WorkspaceContext = Depends(get_org_workspace_context),
    ) -> WorkspaceContext:
        if ctx.role not in allowed:
            raise AppError(
                403,
                "FORBIDDEN_ROLE",
                f"Role '{ctx.role}' is not authorized to perform this action.",
            )
        return ctx

    return _dependency


def require_export_permission(
    ctx: WorkspaceContext = Depends(get_workspace_context),
) -> WorkspaceContext:
    """Enforce explicit export permission (denies viewers without can_export=true)."""
    if not ctx.can_export:
        raise AppError(
            403,
            "FORBIDDEN_EXPORT",
            "You do not have permission to export data from this workspace.",
        )
    return ctx
