"""Workspace, membership, invitation, session revocation, and audit services."""

from __future__ import annotations

import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.contracts import Role
from app.core.errors import AppError
from app.core.middleware import get_request_id
from app.core.security import hash_token
from app.db.base import utcnow
from app.db.models import AuditEvent, Invitation, Location, Membership, Organisation, Profile

_VALID_ROLES = {r.value for r in Role}


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "workspace"
    return f"{base[:80]}-{secrets.token_hex(4)}"


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def record_audit_event(
    db: Session,
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
    actor_label: str,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    details: dict[str, Any] | None = None,
) -> AuditEvent:
    """Append an immutable audit log entry inside the active transaction."""
    event = AuditEvent(
        org_id=org_id,
        actor_user_id=actor_user_id,
        actor_label=actor_label,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        details_json=details or {},
        request_id=get_request_id(),
    )
    db.add(event)
    return event


def create_workspace(
    db: Session,
    *,
    user: Profile,
    name: str,
    currency: str = "INR",
    timezone: str = "Asia/Kolkata",
    review_interval_days: int = 7,
    default_unit: str = "unit",
    first_location_code: str = "WH-1",
    first_location_name: str = "Main Warehouse",
) -> tuple[Organisation, Location, Membership]:
    """Create a new workspace, owner membership, and initial location."""
    org = Organisation(
        name=name.strip(),
        slug=_slugify(name),
        currency=currency.strip().upper(),
        timezone=timezone.strip(),
        review_interval_days=review_interval_days,
        default_unit=default_unit.strip(),
    )
    db.add(org)
    db.flush()

    membership = Membership(
        org_id=org.id,
        user_id=user.id,
        role=Role.OWNER.value,
        can_export=True,
        status="active",
    )
    db.add(membership)

    location = Location(
        org_id=org.id,
        code=first_location_code.strip(),
        name=first_location_name.strip(),
        location_type="warehouse",
        timezone=timezone.strip(),
    )
    db.add(location)

    if user.primary_org_id is None:
        user.primary_org_id = org.id

    record_audit_event(
        db,
        org_id=org.id,
        actor_user_id=user.id,
        actor_label=user.email,
        action="workspace_created",
        resource_type="organisation",
        resource_id=str(org.id),
        details={"name": org.name, "currency": org.currency, "default_location": location.code},
    )
    db.commit()
    db.refresh(org)
    db.refresh(location)
    db.refresh(membership)
    return org, location, membership


def update_workspace_settings(
    db: Session,
    *,
    org: Organisation,
    actor: Profile,
    updates: dict[str, Any],
) -> Organisation:
    """Update mutable workspace policy settings."""
    allowed_fields = {
        "name",
        "review_interval_days",
        "service_level_target",
        "two_person_review",
        "allow_solo_owner_approval",
        "retention_days",
        "use_india_holidays",
        "planner_can_export",
    }
    changed: dict[str, Any] = {}
    for field, val in updates.items():
        if field not in allowed_fields or val is None:
            continue
        if field == "service_level_target":
            val = Decimal(str(val))
            if val <= Decimal("0") or val >= Decimal("1"):
                raise AppError(
                    422, "VALIDATION_ERROR", "service_level_target must be between 0 and 1."
                )
        setattr(org, field, val)
        changed[field] = str(val) if isinstance(val, Decimal) else val

    record_audit_event(
        db,
        org_id=org.id,
        actor_user_id=actor.id,
        actor_label=actor.email,
        action="workspace_settings_updated",
        resource_type="organisation",
        resource_id=str(org.id),
        details=changed,
    )
    db.commit()
    db.refresh(org)
    return org


def _active_owner_count(db: Session, org_id: uuid.UUID) -> int:
    count = db.scalar(
        select(func.count(Membership.id)).where(
            Membership.org_id == org_id,
            Membership.role == Role.OWNER.value,
            Membership.status == "active",
        )
    )
    return int(count or 0)


def update_member(
    db: Session,
    *,
    org: Organisation,
    actor: Profile,
    member_id: uuid.UUID,
    role: str | None = None,
    can_export: bool | None = None,
) -> tuple[Membership, Profile]:
    """Update a member's role or export flag while protecting the last owner."""
    row = db.execute(
        select(Membership, Profile)
        .join(Profile, Profile.id == Membership.user_id)
        .where(Membership.id == member_id, Membership.org_id == org.id)
    ).first()
    if row is None:
        raise AppError(404, "NOT_FOUND", "Workspace member not found.")
    membership, target_profile = row

    if role is not None:
        if role not in _VALID_ROLES:
            raise AppError(422, "VALIDATION_ERROR", f"Invalid role '{role}'.")
        if (
            membership.role == Role.OWNER.value
            and membership.status == "active"
            and role != Role.OWNER.value
            and _active_owner_count(db, org.id) <= 1
        ):
            raise AppError(
                409,
                "LAST_OWNER_PROTECTED",
                "Cannot demote the last active owner of the workspace.",
            )
        membership.role = role

    if can_export is not None:
        membership.can_export = bool(can_export)

    record_audit_event(
        db,
        org_id=org.id,
        actor_user_id=actor.id,
        actor_label=actor.email,
        action="member_updated",
        resource_type="membership",
        resource_id=str(membership.id),
        details={"role": membership.role, "can_export": membership.can_export},
    )
    db.commit()
    db.refresh(membership)
    return membership, target_profile


def remove_member(
    db: Session,
    *,
    org: Organisation,
    actor: Profile,
    member_id: uuid.UUID,
) -> None:
    """Remove a member (protecting last owner) and immediately revoke stale tokens."""
    row = db.execute(
        select(Membership, Profile)
        .join(Profile, Profile.id == Membership.user_id)
        .where(Membership.id == member_id, Membership.org_id == org.id)
    ).first()
    if row is None:
        raise AppError(404, "NOT_FOUND", "Workspace member not found.")
    membership, target_profile = row

    if (
        membership.role == Role.OWNER.value
        and membership.status == "active"
        and _active_owner_count(db, org.id) <= 1
    ):
        raise AppError(
            409,
            "LAST_OWNER_PROTECTED",
            "Cannot remove the last active owner of the workspace.",
        )

    membership.status = "removed"
    # Invalidate active JWTs for the removed user immediately (401 TOKEN_REVOKED)
    target_profile.auth_revoked_after = utcnow()
    if target_profile.primary_org_id == org.id:
        target_profile.primary_org_id = None

    record_audit_event(
        db,
        org_id=org.id,
        actor_user_id=actor.id,
        actor_label=actor.email,
        action="member_removed",
        resource_type="membership",
        resource_id=str(membership.id),
        details={"removed_user_id": str(target_profile.id)},
    )
    db.commit()


def create_invitation(
    db: Session,
    *,
    org: Organisation,
    actor: Profile,
    email: str,
    role: str,
    can_export: bool = False,
    expires_in_hours: int = 72,
) -> tuple[Invitation, str]:
    """Create a single-use expiring workspace invitation returning raw token once."""
    if role not in _VALID_ROLES:
        raise AppError(422, "VALIDATION_ERROR", f"Invalid invitation role '{role}'.")
    if expires_in_hours < 1 or expires_in_hours > 720:
        raise AppError(422, "VALIDATION_ERROR", "expires_in_hours must be between 1 and 720.")

    raw_token = secrets.token_urlsafe(32)
    invitation = Invitation(
        org_id=org.id,
        email=email.strip().lower(),
        role=role,
        can_export=bool(can_export),
        token_hash=hash_token(raw_token),
        invited_by_user_id=actor.id,
        expires_at=utcnow() + timedelta(hours=expires_in_hours),
    )
    db.add(invitation)
    db.flush()

    record_audit_event(
        db,
        org_id=org.id,
        actor_user_id=actor.id,
        actor_label=actor.email,
        action="invitation_created",
        resource_type="invitation",
        resource_id=str(invitation.id),
        details={"role": role, "expires_at": invitation.expires_at.isoformat()},
    )
    db.commit()
    db.refresh(invitation)
    return invitation, raw_token


def accept_invitation(
    db: Session,
    *,
    user: Profile,
    raw_token: str,
) -> tuple[Organisation, Membership]:
    """Accept a single-use expiring invitation via SHA-256 token lookup."""
    token_digest = hash_token(raw_token.strip())
    invitation = db.scalar(select(Invitation).where(Invitation.token_hash == token_digest))
    if invitation is None:
        raise AppError(404, "NOT_FOUND", "Invitation token is invalid.")
    if invitation.accepted_at is not None or invitation.revoked_at is not None:
        raise AppError(409, "CONFLICT_IDEMPOTENCY", "Invitation has already been used or revoked.")
    if _as_utc(invitation.expires_at) <= utcnow():
        raise AppError(422, "INVITATION_EXPIRED", "Invitation token has expired.")

    if user.email.strip().lower() != invitation.email.strip().lower():
        raise AppError(
            403,
            "TENANT_ACCESS_DENIED",
            "Invitation was issued for a different email address.",
        )

    org = db.get(Organisation, invitation.org_id)
    if org is None:
        raise AppError(404, "NOT_FOUND", "Workspace no longer exists.")

    membership = db.scalar(
        select(Membership).where(
            Membership.org_id == org.id, Membership.user_id == user.id
        )
    )
    if membership is None:
        membership = Membership(
            org_id=org.id,
            user_id=user.id,
            role=invitation.role,
            can_export=invitation.can_export,
            status="active",
        )
        db.add(membership)
    else:
        membership.role = invitation.role
        membership.can_export = invitation.can_export
        membership.status = "active"

    invitation.accepted_at = utcnow()
    invitation.accepted_by_user_id = user.id
    if user.primary_org_id is None:
        user.primary_org_id = org.id

    record_audit_event(
        db,
        org_id=org.id,
        actor_user_id=user.id,
        actor_label=user.email,
        action="invitation_accepted",
        resource_type="invitation",
        resource_id=str(invitation.id),
        details={"role": invitation.role},
    )
    db.commit()
    db.refresh(membership)
    return org, membership


def revoke_user_sessions(db: Session, *, user: Profile) -> datetime:
    """Invalidate all tokens issued at or before current timestamp."""
    now = utcnow()
    user.auth_revoked_after = now
    if user.primary_org_id is not None:
        record_audit_event(
            db,
            org_id=user.primary_org_id,
            actor_user_id=user.id,
            actor_label=user.email,
            action="sessions_revoked",
            resource_type="profile",
            resource_id=str(user.id),
            details={"revoked_after": now.isoformat()},
        )
    db.commit()
    return now
