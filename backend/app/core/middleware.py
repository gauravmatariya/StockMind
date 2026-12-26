"""Request ID propagation middleware and secret-redacting logging filter."""

from __future__ import annotations

import logging
import re
import uuid
from contextvars import ContextVar

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

_REQUEST_ID_CTX: ContextVar[str] = ContextVar("request_id", default="req_unknown")
_SAFE_REQ_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")

_SECRET_PATTERNS = [
    re.compile(r"(Bearer\s+)[A-Za-z0-9._-]+", re.IGNORECASE),
    re.compile(r"(postgres(?:ql)?(?:\+\w+)?://[^:\s]+:)[^@\s]+(@)", re.IGNORECASE),
    re.compile(r"(password\s*[=:]\s*)[^\s&'\"]+", re.IGNORECASE),
    re.compile(r"(token\s*[=:]\s*)[^\s&'\"]+", re.IGNORECASE),
    re.compile(r"(service_role_key\s*[=:]\s*)[^\s&'\"]+", re.IGNORECASE),
    re.compile(r"(shpat_)[A-Za-z0-9]+", re.IGNORECASE),
]


def get_request_id() -> str:
    """Return current request's correlation ID."""
    return _REQUEST_ID_CTX.get()


def redact_secrets(text: str) -> str:
    """Mask connection passwords, bearer tokens, and secrets before logging."""
    masked = text
    for pattern in _SECRET_PATTERNS:
        if pattern.groups >= 2:
            masked = pattern.sub(r"\1[REDACTED]\2", masked)
        else:
            masked = pattern.sub(r"\1[REDACTED]", masked)
    return masked


class SecretRedactingFilter(logging.Filter):
    """Logging filter preventing accidental secret or DSN credential output."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_secrets(a) if isinstance(a, str) else a for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: redact_secrets(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Attach and echo `X-Request-Id` on every request and response."""

    async def dispatch(self, request: Request, call_next) -> Response:  # type: ignore[override]
        incoming = request.headers.get("X-Request-Id", "").strip()
        req_id = (
            incoming if _SAFE_REQ_ID_RE.match(incoming) else f"req_{uuid.uuid4().hex[:16]}"
        )
        request.state.request_id = req_id
        token = _REQUEST_ID_CTX.set(req_id)
        try:
            response = await call_next(request)
        finally:
            _REQUEST_ID_CTX.reset(token)
        response.headers["X-Request-Id"] = req_id
        return response
