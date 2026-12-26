"""FastAPI application factory, middleware, and standardized error handlers."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.v1.router import api_v1_router
from app.core.config import get_settings
from app.core.errors import AppError, error_envelope
from app.core.middleware import RequestIdMiddleware, SecretRedactingFilter, get_request_id
from app.domain.exceptions import StockMindDomainError

logger = logging.getLogger("stockmind")


def _configure_logging() -> None:
    redactor = SecretRedactingFilter()
    for name in ("", "stockmind", "uvicorn", "uvicorn.error", "uvicorn.access"):
        target = logging.getLogger(name)
        if not any(isinstance(f, SecretRedactingFilter) for f in target.filters):
            target.addFilter(redactor)


def _attach_request_id(request: Request, resp: JSONResponse) -> JSONResponse:
    req_id = getattr(request.state, "request_id", None) or get_request_id()
    resp.headers["X-Request-Id"] = req_id
    return resp


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    _configure_logging()
    yield


def create_app() -> FastAPI:
    """Build and configure the StockMind FastAPI application."""
    settings = get_settings()
    app = FastAPI(
        title="StockMind AI Inventory Intelligence API",
        version="0.1.0",
        lifespan=_lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-Id", "Content-Disposition"],
    )
    app.add_middleware(RequestIdMiddleware)

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        req_id = getattr(request.state, "request_id", None) or get_request_id()
        resp = JSONResponse(
            status_code=exc.status_code,
            content=error_envelope(
                code=exc.code,
                message=exc.message,
                request_id=req_id,
                details=exc.details,
            ),
            headers=exc.headers,
        )
        return _attach_request_id(request, resp)

    @app.exception_handler(StockMindDomainError)
    async def handle_domain_error(request: Request, exc: StockMindDomainError) -> JSONResponse:
        req_id = getattr(request.state, "request_id", None) or get_request_id()
        resp = JSONResponse(
            status_code=422,
            content=error_envelope(
                code=exc.code,
                message=str(exc),
                request_id=req_id,
                details={},
            ),
        )
        return _attach_request_id(request, resp)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        req_id = getattr(request.state, "request_id", None) or get_request_id()
        sanitized = [
            {
                "loc": [str(part) for part in err.get("loc", ())],
                "msg": str(err.get("msg", "Invalid value")),
                "type": str(err.get("type", "value_error")),
            }
            for err in exc.errors()
        ]
        resp = JSONResponse(
            status_code=422,
            content=error_envelope(
                code="VALIDATION_ERROR",
                message="Request validation failed.",
                request_id=req_id,
                details={"fields": sanitized},
            ),
        )
        return _attach_request_id(request, resp)

    @app.exception_handler(StarletteHTTPException)
    @app.exception_handler(HTTPException)
    async def handle_http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        req_id = getattr(request.state, "request_id", None) or get_request_id()
        code_map = {
            401: "UNAUTHORIZED",
            403: "FORBIDDEN_ROLE",
            404: "NOT_FOUND",
            409: "CONFLICT_VERSION_MISMATCH",
            422: "VALIDATION_ERROR",
            429: "RATE_LIMITED",
        }
        resp = JSONResponse(
            status_code=exc.status_code,
            content=error_envelope(
                code=code_map.get(exc.status_code, f"HTTP_{exc.status_code}"),
                message=str(exc.detail) if exc.detail else "Request failed.",
                request_id=req_id,
                details={},
            ),
        )
        return _attach_request_id(request, resp)

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        req_id = getattr(request.state, "request_id", None) or get_request_id()
        logger.error("Unhandled API exception [%s]: %s", req_id, type(exc).__name__)
        resp = JSONResponse(
            status_code=500,
            content=error_envelope(
                code="INTERNAL_ERROR",
                message="An unexpected internal error occurred.",
                request_id=req_id,
                details={},
            ),
        )
        return _attach_request_id(request, resp)

    app.include_router(api_v1_router)
    return app


app = create_app()
