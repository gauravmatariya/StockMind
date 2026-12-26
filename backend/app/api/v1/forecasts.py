"""Forecasting, backtesting, and durable async job endpoints."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.domain_bridge import (
    _load_sku_location_pairs,
    _workspace_today,
    compute_forecast_data_version,
    persist_sku_forecast_chunk,
)
from app.auth import WorkspaceContext, get_workspace_context, require_roles
from app.auth.service import record_audit_event
from app.contracts import DemandSegment
from app.core.errors import AppError
from app.db.base import utcnow
from app.db.models import (
    AsyncJob,
    BacktestMetric,
    ForecastPrediction,
    ForecastRun,
    Location,
    Organisation,
    Product,
)
from app.db.session import get_db
from app.jobs.runner import cancel_job, enqueue_or_get_job, execute_chunked_job, get_job_for_org

router = APIRouter(tags=["forecasts-and-jobs"])


class ForecastCreateBody(BaseModel):
    cutoff_date: date | None = None
    horizon_days: int = Field(default=30, ge=1, le=90)
    granularity: str = "daily"
    idempotency_key: str | None = Field(default=None, max_length=128)


def _run_forecast_job_chunks(
    db: Session,
    *,
    org: Organisation,
    job: AsyncJob,
    run: ForecastRun,
    chunk_size: int = 10,
) -> AsyncJob:
    pairs = _load_sku_location_pairs(db, org)
    run.status = "running"
    db.commit()

    def _process(session: Session, active_job: AsyncJob, chunk: Any) -> dict[str, Any]:
        saved = persist_sku_forecast_chunk(
            session, org=org, run=run, pairs_chunk=list(chunk)
        )
        prev = int((active_job.result_json or {}).get("predictions_saved", 0))
        return {"run_id": str(run.id), "predictions_saved": prev + saved}

    try:
        updated_job = execute_chunked_job(
            db, job=job, items=pairs, process_chunk=_process, chunk_size=chunk_size
        )
        if updated_job.status == "completed":
            run.status = "completed"
            run.completed_at = utcnow()
            db.commit()
        return updated_job
    except Exception:
        run.status = "failed"
        db.commit()
        raise


@router.post("/forecasts", status_code=status.HTTP_202_ACCEPTED)
def trigger_forecast_run(
    body: ForecastCreateBody,
    ctx: WorkspaceContext = Depends(require_roles("owner", "planner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if body.granularity not in {"daily", "weekly"}:
        raise AppError(422, "VALIDATION_ERROR", "granularity must be 'daily' or 'weekly'.")
    cutoff = body.cutoff_date or _workspace_today(ctx.org)
    pairs = _load_sku_location_pairs(db, ctx.org)

    job, created = enqueue_or_get_job(
        db,
        org_id=ctx.org.id,
        job_type="forecast_run",
        payload={
            "cutoff_date": cutoff.isoformat(),
            "horizon_days": body.horizon_days,
            "granularity": body.granularity,
        },
        total_items=len(pairs),
        idempotency_key=body.idempotency_key,
        created_by_user_id=ctx.user.id,
    )

    run = db.scalar(
        select(ForecastRun).where(
            ForecastRun.org_id == ctx.org.id, ForecastRun.job_id == job.id
        )
    )
    if run is None:
        run = ForecastRun(
            org_id=ctx.org.id,
            job_id=job.id,
            cutoff_date=cutoff,
            horizon_days=body.horizon_days,
            granularity=body.granularity,
            data_version=compute_forecast_data_version(db, ctx.org.id),
            random_seed=42,
            status="queued",
            created_by_user_id=ctx.user.id,
        )
        db.add(run)
        db.commit()
        db.refresh(run)

    if created or job.status in {"queued", "failed"}:
        job = _run_forecast_job_chunks(db, org=ctx.org, job=job, run=run)
        record_audit_event(
            db,
            org_id=ctx.org.id,
            actor_user_id=ctx.user.id,
            actor_label=ctx.user.email,
            action="forecast_run_executed",
            resource_type="forecast_run",
            resource_id=str(run.id),
            details={"job_id": str(job.id), "status": job.status, "skus": len(pairs)},
        )
        db.commit()

    return {"job_id": str(job.id), "run_id": str(run.id), "status": job.status}


def _build_forecast_lab_response(
    db: Session,
    org: Organisation,
    *,
    segment: str | None = None,
    horizon_days: int | None = None,
    model_name: str | None = None,
) -> dict[str, Any]:
    run = db.scalar(
        select(ForecastRun)
        .where(ForecastRun.org_id == org.id, ForecastRun.status == "completed")
        .order_by(ForecastRun.created_at.desc())
    )
    if run is None:
        return {
            "run_id": None,
            "cutoff_date": _workspace_today(org).isoformat(),
            "horizon_days": horizon_days or 30,
            "data_version": compute_forecast_data_version(db, org.id),
            "random_seed": 42,
            "segments": [s.value for s in DemandSegment],
            "models": [],
            "sku_results": [],
        }

    bt_q = select(BacktestMetric).where(
        BacktestMetric.org_id == org.id, BacktestMetric.run_id == run.id
    )
    if segment and segment != "all":
        bt_q = bt_q.where(BacktestMetric.demand_segment == segment)
    if horizon_days:
        bt_q = bt_q.where(BacktestMetric.horizon_days == horizon_days)
    if model_name:
        bt_q = bt_q.where(BacktestMetric.model_name == model_name)

    bt_rows = list(db.scalars(bt_q).all())
    grouped: dict[tuple[str, str, int], list[BacktestMetric]] = {}
    for row in bt_rows:
        grouped.setdefault((row.model_name, row.demand_segment, row.horizon_days), []).append(row)

    models_out: list[dict[str, Any]] = []
    for (m_name, seg_val, h_days), entries in sorted(grouped.items()):
        wapes = [float(e.wape) for e in entries if e.wape is not None]
        covs = [float(e.interval_coverage) for e in entries if e.interval_coverage is not None]
        fills = [float(e.sim_fill_rate) for e in entries if e.sim_fill_rate is not None]
        models_out.append(
            {
                "model_name": m_name,
                "baseline_name": entries[0].baseline_name,
                "demand_segment": seg_val,
                "horizon_days": h_days,
                "mae": round(sum(float(e.mae) for e in entries) / len(entries), 4),
                "wape": round(sum(wapes) / len(wapes), 4) if wapes else None,
                "signed_bias": round(
                    sum(float(e.signed_bias) for e in entries) / len(entries), 4
                ),
                "interval_coverage": round(sum(covs) / len(covs), 4) if covs else None,
                "sample_size": sum(e.sample_size for e in entries),
                "is_winner": any(e.is_winner for e in entries),
                "sim_fill_rate": round(sum(fills) / len(fills), 4) if fills else None,
                "sim_stockout_days": sum(e.sim_stockout_days or 0 for e in entries),
                "sim_avg_inventory_minor": int(
                    round(sum(e.sim_avg_inventory_minor or 0 for e in entries) / len(entries))
                ),
                "sim_cash_required_minor": sum(e.sim_cash_required_minor or 0 for e in entries),
            }
        )

    pred_rows = db.execute(
        select(ForecastPrediction, Product.sku, Product.name, Location.code)
        .join(Product, Product.id == ForecastPrediction.product_id)
        .join(Location, Location.id == ForecastPrediction.location_id)
        .where(ForecastPrediction.org_id == org.id, ForecastPrediction.run_id == run.id)
        .order_by(Product.sku.asc(), ForecastPrediction.target_date.asc())
    ).all()

    by_pair: dict[tuple[str, str], dict[str, Any]] = {}
    for pred, sku, prod_name, loc_code in pred_rows:
        if segment and segment != "all" and pred.demand_segment != segment:
            continue
        key = (sku, loc_code)
        if key not in by_pair:
            expl = pred.explanation_json or {}
            bt_comp = expl.get("backtest_comparison") or []
            win_bt = next((b for b in bt_comp if b.get("is_winner")), bt_comp[0] if bt_comp else None)
            by_pair[key] = {
                "sku": sku,
                "product_name": prod_name,
                "location_code": loc_code,
                "cutoff_date": run.cutoff_date.isoformat(),
                "horizon_days": run.horizon_days,
                "selected_model": pred.selected_model,
                "model_version": pred.model_version,
                "demand_segment": pred.demand_segment,
                "confidence_level": pred.confidence_level,
                "history_days": expl.get("history_days"),
                "mae": win_bt.get("mae") if win_bt else None,
                "wape": win_bt.get("wape") if win_bt else None,
                "signed_bias": win_bt.get("signed_bias") if win_bt else None,
                "interval_coverage": win_bt.get("interval_coverage") if win_bt else None,
                "protection_period_quantile": (
                    str(pred.protection_period_quantile)
                    if pred.protection_period_quantile is not None
                    else None
                ),
                "explanation": expl,
                "points": [],
            }
        by_pair[key]["points"].append(
            {
                "target_date": pred.target_date.isoformat(),
                "p10": str(pred.p10) if pred.p10 is not None else None,
                "p50": str(pred.p50),
                "p90": str(pred.p90) if pred.p90 is not None else None,
            }
        )

    return {
        "run_id": str(run.id),
        "cutoff_date": run.cutoff_date.isoformat(),
        "horizon_days": run.horizon_days,
        "data_version": run.data_version,
        "random_seed": run.random_seed,
        "segments": [s.value for s in DemandSegment],
        "models": models_out,
        "sku_results": list(by_pair.values()),
    }


@router.get("/forecasts")
def get_forecasts(
    segment: str | None = Query(default=None),
    horizon_days: int | None = Query(default=None, ge=1, le=90),
    model_name: str | None = Query(default=None),
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return _build_forecast_lab_response(
        db, ctx.org, segment=segment, horizon_days=horizon_days, model_name=model_name
    )


@router.get("/backtests")
def get_backtests(
    segment: str | None = Query(default=None),
    horizon_days: int | None = Query(default=None, ge=1, le=90),
    model_name: str | None = Query(default=None),
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return _build_forecast_lab_response(
        db, ctx.org, segment=segment, horizon_days=horizon_days, model_name=model_name
    )


def _serialize_job(job: AsyncJob) -> dict[str, Any]:
    return {
        "id": str(job.id),
        "job_type": job.job_type,
        "status": job.status,
        "progress_pct": job.progress_pct,
        "cursor_offset": job.cursor_offset,
        "total_items": job.total_items,
        "result_json": job.result_json,
        "error_message": job.error_message,
    }


@router.get("/jobs/{job_id}")
def get_job_status(
    job_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    job = get_job_for_org(db, ctx.org.id, job_id)
    return _serialize_job(job)


@router.post("/jobs/{job_id}/resume")
def resume_async_job(
    job_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_roles("owner", "planner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    job = get_job_for_org(db, ctx.org.id, job_id)
    if job.status == "completed":
        return _serialize_job(job)
    if job.status == "cancelled":
        raise AppError(409, "CONFLICT_IDEMPOTENCY", "Cancelled job cannot be resumed.")

    if job.job_type == "forecast_run":
        run = db.scalar(
            select(ForecastRun).where(
                ForecastRun.org_id == ctx.org.id, ForecastRun.job_id == job.id
            )
        )
        if run is None:
            raise AppError(404, "NOT_FOUND", "Associated forecast run not found.")
        job = _run_forecast_job_chunks(db, org=ctx.org, job=job, run=run, chunk_size=5)
        return _serialize_job(job)

    # Generic payload-based chunked job resumption
    items = list((job.payload_json or {}).get("items", range(job.total_items)))
    job = execute_chunked_job(
        db,
        job=job,
        items=items,
        process_chunk=lambda _s, j, chunk: {
            "processed_count": int((j.result_json or {}).get("processed_count", 0))
            + len(chunk)
        },
        chunk_size=5,
    )
    return _serialize_job(job)


@router.post("/jobs/{job_id}/cancel")
def cancel_async_job(
    job_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_roles("owner", "planner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    job = cancel_job(db, org_id=ctx.org.id, job_id=job_id)
    return _serialize_job(job)
