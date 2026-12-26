"""Isolated sample-mode endpoints operating solely on ephemeral demo store data."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.api.domain_bridge import serialize_constrained_plan_result
from app.contracts import SampleScenarioRequest
from app.core.errors import AppError
from app.domain.sample_store import (
    get_sample_forecast_lab,
    get_sample_inventory,
    get_sample_overview,
    get_sample_sku_projection,
    get_sample_suppliers,
    simulate_sample_scenario,
)
from app.exports.generator import generate_plan_export_bytes

router = APIRouter(prefix="/sample", tags=["sample"])

_SAMPLE_CACHE_CONTROL = "public, max-age=60, stale-while-revalidate=300"


class SamplePlannerSimulateBody(BaseModel):
    name: str = "Sample Replenishment Simulation"
    budget_minor: int | None = None
    budget_inr: float | None = None
    location_codes: list[str] | None = None
    warehouse_code: str | None = None
    service_target: float = Field(default=0.95, gt=0.0, lt=1.0)
    promo_uplift_pct: float = 0.0
    supplier_delay_days: int = Field(default=0, ge=0)
    delayed_supplier_code: str | None = None
    as_of_date: date | None = None
    timestamp_utc: datetime | None = None


class SampleExportBody(SamplePlannerSimulateBody):
    export_type: str = "csv"


def _to_sample_request(body: SamplePlannerSimulateBody) -> SampleScenarioRequest:
    if body.budget_inr is not None:
        budget_inr = body.budget_inr
    elif body.budget_minor is not None:
        budget_inr = body.budget_minor / 100.0
    else:
        budget_inr = 250000.0
    warehouse = body.warehouse_code or (body.location_codes[0] if body.location_codes else None)
    return SampleScenarioRequest(
        budget_inr=budget_inr,
        supplier_delay_days=body.supplier_delay_days,
        delayed_supplier_code=body.delayed_supplier_code,
        service_target=body.service_target,
        promo_uplift_pct=body.promo_uplift_pct,
        warehouse_code=warehouse,
        as_of_date=body.as_of_date,
        timestamp_utc=body.timestamp_utc,
    )


@router.get("/overview")
def sample_overview(
    response: Response,
    location_code: str | None = Query(default=None),
    supplier_code: str | None = Query(default=None),
    category: str | None = Query(default=None),
    status: str | None = Query(default=None),
    budget_minor: int | None = Query(default=None),
    delay_days: int = Query(default=0, ge=0),
    delayed_supplier: str | None = Query(default=None),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = _SAMPLE_CACHE_CONTROL
    return get_sample_overview(
        location_code=location_code,
        supplier_code=supplier_code,
        category=category,
        status=status,
        budget_minor=budget_minor,
        delay_days=delay_days,
        delayed_supplier=delayed_supplier,
    )


@router.get("/inventory")
def sample_inventory(
    response: Response,
    search: str | None = Query(default=None),
    location_code: str | None = Query(default=None),
    supplier_code: str | None = Query(default=None),
    category: str | None = Query(default=None),
    status: str | None = Query(default=None),
    sort_by: str = Query(default="days_to_shortage"),
    sort_dir: str = Query(default="asc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = _SAMPLE_CACHE_CONTROL
    return get_sample_inventory(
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
def sample_sku_projection(
    sku: str,
    response: Response,
    location_code: str | None = Query(default=None),
    horizon_days: int = Query(default=30, ge=1, le=90),
    granularity: str = Query(default="daily"),
) -> dict[str, Any]:
    res = get_sample_sku_projection(
        sku,
        location_code=location_code,
        horizon_days=horizon_days,
        granularity=granularity,
    )
    if res is None:
        raise AppError(404, "NOT_FOUND", f"Sample SKU '{sku}' not found.")
    response.headers["Cache-Control"] = _SAMPLE_CACHE_CONTROL
    return res


@router.get("/forecast-lab")
def sample_forecast_lab(
    response: Response,
    segment: str | None = Query(default=None),
    horizon_days: int = Query(default=30, ge=1, le=90),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = _SAMPLE_CACHE_CONTROL
    return get_sample_forecast_lab(segment=segment, horizon_days=horizon_days)


@router.get("/suppliers")
def sample_suppliers(response: Response) -> dict[str, Any]:
    response.headers["Cache-Control"] = _SAMPLE_CACHE_CONTROL
    return get_sample_suppliers()


@router.post("/planner/simulate")
def sample_planner_simulate(body: SamplePlannerSimulateBody) -> dict[str, Any]:
    req = _to_sample_request(body)
    result = simulate_sample_scenario(req)
    return {
        "plan": serialize_constrained_plan_result(
            result,
            plan_id="sample-sim-plan",
            version=1,
            name=body.name,
            status="draft",
            stale_reason=None,
            scenario_inputs={
                "service_target": req.service_target,
                "promo_uplift_pct": req.promo_uplift_pct,
                "supplier_delay_days": req.supplier_delay_days,
                "delayed_supplier_code": req.delayed_supplier_code,
                "lead_time_multiplier": 1.0,
            },
            review_decisions=[],
        )
    }


@router.post("/export")
def sample_export(body: SampleExportBody) -> Response:
    req = _to_sample_request(body)
    result = simulate_sample_scenario(req)
    plan_payload = serialize_constrained_plan_result(
        result,
        plan_id="sample-sim-plan",
        version=1,
        name=body.name,
        status="draft",
        stale_reason=None,
        scenario_inputs={
            "service_target": req.service_target,
            "promo_uplift_pct": req.promo_uplift_pct,
            "supplier_delay_days": req.supplier_delay_days,
            "delayed_supplier_code": req.delayed_supplier_code,
        },
        review_decisions=[],
    )
    content, filename, content_type = generate_plan_export_bytes(
        export_type=body.export_type,
        plan_payload=plan_payload,
        workspace_name="Sample Indian FMCG Store",
    )
    return Response(
        content=content,
        media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
