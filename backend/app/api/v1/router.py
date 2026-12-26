"""Top-level API v1 router aggregation."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    exports,
    forecasts,
    health,
    imports,
    integrations,
    inventory,
    master_data,
    plans,
    sample,
    workspaces,
)

api_v1_router = APIRouter(prefix="/api/v1")

api_v1_router.include_router(health.router)
api_v1_router.include_router(sample.router)
api_v1_router.include_router(workspaces.router)
api_v1_router.include_router(master_data.router)
api_v1_router.include_router(imports.router)
api_v1_router.include_router(integrations.router)
api_v1_router.include_router(forecasts.router)
api_v1_router.include_router(inventory.router)
api_v1_router.include_router(plans.router)
api_v1_router.include_router(exports.router)
