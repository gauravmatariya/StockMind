"""Supabase JWKS (ES256/RS256) and optional HS256 JWT verification."""

from __future__ import annotations

import uuid
from functools import lru_cache
from typing import Any

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from pydantic import BaseModel

from app.core.config import get_settings, is_placeholder
from app.core.errors import AppError

_bearer_scheme = HTTPBearer(auto_error=False)


class TokenClaims(BaseModel):
    """Normalized authenticated JWT claims."""

    sub: uuid.UUID
    email: str | None = None
    full_name: str | None = None
    iat: int | None = None
    exp: int | None = None
    role: str | None = None


@lru_cache(maxsize=4)
def _get_jwk_client(jwks_url: str) -> PyJWKClient:
    return PyJWKClient(jwks_url, cache_keys=True)


def decode_supabase_jwt(token: str) -> TokenClaims:
    """Verify and decode a Supabase Bearer JWT using JWKS or optional HS256 secret."""
    settings = get_settings()
    try:
        header = jwt.get_unverified_header(token)
    except jwt.InvalidTokenError as exc:
        raise AppError(401, "UNAUTHORIZED", "Malformed authentication token.") from exc

    alg = str(header.get("alg", "")).upper()
    payload: dict[str, Any]
    try:
        if alg in {"ES256", "RS256"}:
            if is_placeholder(settings.SUPABASE_URL):
                raise AppError(
                    401, "UNAUTHORIZED", "Authentication provider JWKS URL is not configured."
                )
            jwks_url = f"{settings.SUPABASE_URL.rstrip('/')}/auth/v1/.well-known/jwks.json"  # type: ignore[union-attr]
            signing_key = _get_jwk_client(jwks_url).get_signing_key_from_jwt(token)
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=[alg],
                options={"verify_aud": False, "require": ["sub", "exp"]},
            )
        elif alg == "HS256" and not is_placeholder(settings.SUPABASE_JWT_SECRET):
            payload = jwt.decode(
                token,
                settings.SUPABASE_JWT_SECRET,  # type: ignore[arg-type]
                algorithms=["HS256"],
                options={"verify_aud": False, "require": ["sub", "exp"]},
            )
        else:
            raise AppError(401, "UNAUTHORIZED", "Unsupported authentication token algorithm.")
    except AppError:
        raise
    except jwt.ExpiredSignatureError as exc:
        raise AppError(401, "SESSION_EXPIRED", "Authentication session has expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise AppError(401, "UNAUTHORIZED", "Invalid authentication token.") from exc

    raw_sub = payload.get("sub")
    try:
        user_id = uuid.UUID(str(raw_sub))
    except (TypeError, ValueError) as exc:
        raise AppError(401, "UNAUTHORIZED", "Token subject is invalid.") from exc

    user_meta = payload.get("user_metadata")
    full_name = None
    if isinstance(user_meta, dict):
        full_name = user_meta.get("full_name") or user_meta.get("name")
    if not full_name and isinstance(payload.get("full_name"), str):
        full_name = payload["full_name"]

    raw_iat = payload.get("iat")
    iat = int(raw_iat) if isinstance(raw_iat, (int, float)) else None
    raw_exp = payload.get("exp")
    exp = int(raw_exp) if isinstance(raw_exp, (int, float)) else None

    return TokenClaims(
        sub=user_id,
        email=payload.get("email"),
        full_name=full_name,
        iat=iat,
        exp=exp,
        role=payload.get("role"),
    )


def verify_bearer_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> TokenClaims:
    """FastAPI dependency extracting and verifying the Bearer token."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise AppError(401, "UNAUTHORIZED", "Missing Bearer authentication token.")
    return decode_supabase_jwt(credentials.credentials)
