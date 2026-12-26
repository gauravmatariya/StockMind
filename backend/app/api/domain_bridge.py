"""Domain, forecasting, and optimization bridge for tenant DB entities."""

from __future__ import annotations

import hashlib
import uuid
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.contracts import (
    CalendarType,
    ConstrainedPlanInput,
    ConstrainedPlanResult,
    ForecastSkuInput,
    InboundLine,
    RecommendationStatus,
    ReplenishmentSkuInput,
    SalesObservation,
    SkuForecastResult,
    SupplierPolicyInput,
)
from app.core.errors import AppError
from app.db.base import utcnow
from app.db.models import (
    Backorder,
    BacktestMetric,
    ForecastPrediction,
    ForecastRun,
    ImportRowIssue,
    Location,
    OrderLine,
    Organisation,
    POLine,
    Product,
    Profile,
    PurchaseOrder,
    RecommendationLine,
    Return,
    ReviewDecision,
    StockPolicy,
    StockSnapshot,
    Supplier,
    SupplierProduct,
)
from app.domain.calendar import MON_TO_SAT_MASK, build_projection_dates, to_kolkata_date
from app.domain.exceptions import StockMindDomainError
from app.domain.replenishment import project_sku_replenishment
from app.forecasting.engine import forecast_sku
from app.optimization.planner import optimize_purchase_plan

_ZERO = Decimal("0")


def _workspace_today(org: Organisation) -> date:
    if org.timezone == "Asia/Kolkata":
        return to_kolkata_date(utcnow())
    return utcnow().date()


def _format_data_readiness(
    *,
    has_sales: bool,
    has_stock: bool,
    has_any_costed: bool,
    active_count: int,
    missing_cost_skus: list[str],
) -> dict[str, Any]:
    has_costs = active_count > 0 and has_any_costed and len(missing_cost_skus) == 0

    blocking_reasons: list[str] = []
    if not has_sales:
        blocking_reasons.append("Missing sales history")
    if not has_stock:
        blocking_reasons.append("Missing current stock snapshot")
    if not has_any_costed:
        blocking_reasons.append("Missing supplier purchase costs (unit_cost_minor)")
    elif missing_cost_skus:
        blocking_reasons.append(
            f"Missing unit_cost_minor for active SKU(s): {', '.join(missing_cost_skus[:5])}"
        )

    return {
        "has_sales_history": has_sales,
        "has_stock_snapshot": has_stock,
        "has_supplier_costs": has_costs,
        "has_open_pos_or_confirmed_none": True,
        "can_approve_purchase_plan": has_sales and has_stock and has_costs,
        "blocking_reasons": blocking_reasons,
        "missing_cost_skus": missing_cost_skus,
    }


def compute_data_readiness(db: Session, org: Organisation) -> dict[str, Any]:
    """Assess whether workspace has minimum data required to approve a purchase plan."""
    has_sales_expr = (
        select(OrderLine.id)
        .where(OrderLine.org_id == org.id, OrderLine.is_reversed.is_(False))
        .exists()
    )
    has_stock_expr = (
        select(StockSnapshot.id)
        .where(StockSnapshot.org_id == org.id, StockSnapshot.is_reversed.is_(False))
        .exists()
    )
    has_costed_expr = (
        select(SupplierProduct.id)
        .where(
            SupplierProduct.org_id == org.id,
            SupplierProduct.unit_cost_minor.is_not(None),
        )
        .exists()
    )
    has_sales, has_stock, has_any_costed = db.execute(
        select(has_sales_expr, has_stock_expr, has_costed_expr)
    ).one()

    prod_has_cost_expr = (
        select(SupplierProduct.id)
        .where(
            SupplierProduct.org_id == org.id,
            SupplierProduct.product_id == Product.id,
            SupplierProduct.unit_cost_minor.is_not(None),
        )
        .exists()
    )
    active_prod_rows = db.execute(
        select(Product.id, Product.sku, prod_has_cost_expr).where(
            Product.org_id == org.id, Product.status == "active"
        )
    ).all()
    missing_cost_skus = [sku for _pid, sku, has_c in active_prod_rows if not has_c]

    return _format_data_readiness(
        has_sales=bool(has_sales),
        has_stock=bool(has_stock),
        has_any_costed=bool(has_any_costed),
        active_count=len(active_prod_rows),
        missing_cost_skus=missing_cost_skus,
    )


def _assemble_sku_location_pairs(
    products: dict[uuid.UUID, Product],
    locations: dict[uuid.UUID, Location],
    snap_pairs: Any,
    order_pairs: Any,
) -> list[tuple[Product, Location]]:
    pairs_set: set[tuple[uuid.UUID, uuid.UUID]] = set()
    for pid, lid in snap_pairs:
        if pid in products and lid in locations:
            pairs_set.add((pid, lid))

    for pid, lid in order_pairs:
        if pid in products and lid in locations:
            pairs_set.add((pid, lid))

    if not pairs_set and products and locations:
        first_loc_id = next(iter(locations))
        for pid in products:
            pairs_set.add((pid, first_loc_id))

    pairs = [(products[pid], locations[lid]) for pid, lid in pairs_set]
    pairs.sort(key=lambda pair: (pair[0].sku, pair[1].code))
    return pairs


def _load_sku_location_pairs(
    db: Session,
    org: Organisation,
    *,
    location_codes: list[str] | None = None,
) -> list[tuple[Product, Location]]:
    products = {
        p.id: p
        for p in db.scalars(select(Product).where(Product.org_id == org.id)).all()
    }
    locs_q = select(Location).where(Location.org_id == org.id, Location.is_active.is_(True))
    if location_codes:
        locs_q = locs_q.where(Location.code.in_(location_codes))
    locations = {loc.id: loc for loc in db.scalars(locs_q).all()}

    snap_pairs = db.execute(
        select(StockSnapshot.product_id, StockSnapshot.location_id)
        .where(StockSnapshot.org_id == org.id, StockSnapshot.is_reversed.is_(False))
        .distinct()
    ).all()
    order_pairs = db.execute(
        select(OrderLine.product_id, OrderLine.location_id)
        .where(OrderLine.org_id == org.id, OrderLine.is_reversed.is_(False))
        .distinct()
    ).all()
    return _assemble_sku_location_pairs(products, locations, snap_pairs, order_pairs)


def _build_forecast_input_for_pair(
    db: Session,
    org: Organisation,
    product: Product,
    location: Location,
) -> ForecastSkuInput:
    lines = list(
        db.scalars(
            select(OrderLine)
            .where(
                OrderLine.org_id == org.id,
                OrderLine.product_id == product.id,
                OrderLine.location_id == location.id,
                OrderLine.is_reversed.is_(False),
            )
            .order_by(OrderLine.sale_date.asc())
        ).all()
    )
    returns = list(
        db.scalars(
            select(Return).where(
                Return.org_id == org.id,
                Return.product_id == product.id,
                Return.location_id == location.id,
                Return.is_reversed.is_(False),
            )
        ).all()
    )
    policy = db.scalar(
        select(StockPolicy).where(
            StockPolicy.org_id == org.id,
            StockPolicy.product_id == product.id,
            StockPolicy.location_id == location.id,
        )
    )

    obs: list[SalesObservation] = [
        SalesObservation(
            business_date=ol.sale_date,
            quantity=Decimal(ol.quantity),
            unit=product.base_unit,
            status=ol.status,
            is_promo=ol.is_promo,
            stockout_censored=ol.stockout_censored,
        )
        for ol in lines
    ]
    for ret in returns:
        obs.append(
            SalesObservation(
                business_date=ret.return_date,
                quantity=Decimal(ret.quantity),
                unit=product.base_unit,
                status="returned",
            )
        )

    future_promos: list[date] = []
    if policy and policy.promo_dates_json:
        for d_str in policy.promo_dates_json:
            try:
                future_promos.append(date.fromisoformat(str(d_str)))
            except ValueError:
                continue

    return ForecastSkuInput(
        sku=product.sku,
        location_code=location.code,
        category=product.category,
        base_unit=product.base_unit,
        status=product.status,
        observations=obs,
        manual_daily_forecast=(
            Decimal(policy.manual_daily_forecast)
            if policy and policy.manual_daily_forecast is not None
            else None
        ),
        promo_uplift_pct=Decimal(policy.promo_uplift_pct) if policy else _ZERO,
        future_promo_dates=future_promos,
    )


def compute_forecast_data_version(db: Session, org_id: uuid.UUID) -> str:
    """Compute a stable SHA-256 fingerprint of operational sales/product state."""
    count_lines, max_date, sum_qty = db.execute(
        select(
            func.count(OrderLine.id),
            func.max(OrderLine.sale_date),
            func.coalesce(func.sum(OrderLine.quantity), 0),
        ).where(OrderLine.org_id == org_id, OrderLine.is_reversed.is_(False))
    ).one()
    digest = hashlib.sha256(f"{org_id}:{count_lines}:{max_date}:{sum_qty}".encode()).hexdigest()
    return f"sha256:{digest[:16]}"


def persist_sku_forecast_chunk(
    db: Session,
    *,
    org: Organisation,
    run: ForecastRun,
    pairs_chunk: list[tuple[Product, Location]],
) -> int:
    """Run `forecast_sku` for a chunk of `(Product, Location)` pairs idempotently."""
    # Preload org forecast inputs & existing predictions once per chunk (avoids N+1 over remote Postgres)
    all_lines = list(
        db.scalars(
            select(OrderLine)
            .where(OrderLine.org_id == org.id, OrderLine.is_reversed.is_(False))
            .order_by(OrderLine.sale_date.asc())
        ).all()
    )
    all_returns = list(
        db.scalars(
            select(Return).where(Return.org_id == org.id, Return.is_reversed.is_(False))
        ).all()
    )
    all_policies = list(
        db.scalars(select(StockPolicy).where(StockPolicy.org_id == org.id)).all()
    )
    existing_pred_keys: set[tuple[uuid.UUID, uuid.UUID, date]] = {
        (pid, lid, td)
        for pid, lid, td in db.execute(
            select(
                ForecastPrediction.product_id,
                ForecastPrediction.location_id,
                ForecastPrediction.target_date,
            ).where(ForecastPrediction.org_id == org.id, ForecastPrediction.run_id == run.id)
        ).all()
    }
    existing_bt_keys: set[tuple[str, str, int]] = {
        (mn, seg, hd)
        for mn, seg, hd in db.execute(
            select(
                BacktestMetric.model_name,
                BacktestMetric.demand_segment,
                BacktestMetric.horizon_days,
            ).where(BacktestMetric.org_id == org.id, BacktestMetric.run_id == run.id)
        ).all()
    }

    lines_by_pair: dict[tuple[uuid.UUID, uuid.UUID], list[OrderLine]] = {}
    for ol in all_lines:
        lines_by_pair.setdefault((ol.product_id, ol.location_id), []).append(ol)
    returns_by_pair: dict[tuple[uuid.UUID, uuid.UUID], list[Return]] = {}
    for ret in all_returns:
        returns_by_pair.setdefault((ret.product_id, ret.location_id), []).append(ret)
    policy_by_pair: dict[tuple[uuid.UUID, uuid.UUID], StockPolicy] = {
        (p.product_id, p.location_id): p for p in all_policies
    }

    new_objects: list[Any] = []
    saved = 0
    for prod, loc in pairs_chunk:
        pair_key = (prod.id, loc.id)
        policy = policy_by_pair.get(pair_key)
        obs: list[SalesObservation] = [
            SalesObservation(
                business_date=ol.sale_date,
                quantity=Decimal(ol.quantity),
                unit=prod.base_unit,
                status=ol.status,
                is_promo=ol.is_promo,
                stockout_censored=ol.stockout_censored,
            )
            for ol in lines_by_pair.get(pair_key, [])
        ]
        for ret in returns_by_pair.get(pair_key, []):
            obs.append(
                SalesObservation(
                    business_date=ret.return_date,
                    quantity=Decimal(ret.quantity),
                    unit=prod.base_unit,
                    status="returned",
                )
            )
        future_promos: list[date] = []
        if policy and policy.promo_dates_json:
            for d_str in policy.promo_dates_json:
                try:
                    future_promos.append(date.fromisoformat(str(d_str)))
                except ValueError:
                    continue

        f_input = ForecastSkuInput(
            sku=prod.sku,
            location_code=loc.code,
            category=prod.category,
            base_unit=prod.base_unit,
            status=prod.status,
            observations=obs,
            manual_daily_forecast=(
                Decimal(policy.manual_daily_forecast)
                if policy and policy.manual_daily_forecast is not None
                else None
            ),
            promo_uplift_pct=Decimal(policy.promo_uplift_pct) if policy else _ZERO,
            future_promo_dates=future_promos,
        )
        try:
            res: SkuForecastResult = forecast_sku(
                f_input,
                cutoff_date=run.cutoff_date,
                horizon_days=run.horizon_days,
                granularity=run.granularity,
                working_days_mask=MON_TO_SAT_MASK,
                use_india_holidays=org.use_india_holidays,
                random_seed=run.random_seed,
            )
        except StockMindDomainError as exc:
            raise AppError(422, exc.code, str(exc)) from exc

        for pt in res.points:
            p_key = (prod.id, loc.id, pt.target_date)
            if p_key in existing_pred_keys:
                continue
            existing_pred_keys.add(p_key)
            new_objects.append(
                ForecastPrediction(
                    org_id=org.id,
                    run_id=run.id,
                    product_id=prod.id,
                    location_id=loc.id,
                    target_date=pt.target_date,
                    selected_model=res.selected_model,
                    model_version=res.model_version,
                    demand_segment=res.demand_segment.value,
                    confidence_level=res.confidence_level.value,
                    p10=pt.p10,
                    p50=pt.p50,
                    p90=pt.p90,
                    protection_period_quantile=res.protection_period_quantile,
                    explanation_json=res.explanation.model_dump(mode="json"),
                )
            )
            saved += 1

        for bt in res.backtest_metrics:
            bt_key = (bt.model_name, bt.demand_segment.value, bt.horizon_days)
            if bt_key not in existing_bt_keys:
                existing_bt_keys.add(bt_key)
                new_objects.append(
                    BacktestMetric(
                        org_id=org.id,
                        run_id=run.id,
                        model_name=bt.model_name,
                        baseline_name=bt.baseline_name,
                        demand_segment=bt.demand_segment.value,
                        horizon_days=bt.horizon_days,
                        mae=Decimal(str(round(bt.mae, 6))),
                        wape=(
                            Decimal(str(round(bt.wape, 6)))
                            if bt.wape is not None
                            else None
                        ),
                        signed_bias=Decimal(str(round(bt.signed_bias, 6))),
                        interval_coverage=(
                            Decimal(str(round(bt.interval_coverage, 4)))
                            if bt.interval_coverage is not None
                            else None
                        ),
                        sample_size=bt.sample_size,
                        is_winner=bt.is_winner,
                        sim_fill_rate=(
                            Decimal(str(round(bt.sim_fill_rate, 4)))
                            if bt.sim_fill_rate is not None
                            else None
                        ),
                        sim_stockout_days=bt.sim_stockout_days,
                        sim_avg_inventory_minor=bt.sim_avg_inventory_minor,
                        sim_cash_required_minor=bt.sim_cash_required_minor,
                    )
                )
    if new_objects:
        db.add_all(new_objects)
    return saved


def _latest_snapshot(
    db: Session, org_id: uuid.UUID, product_id: uuid.UUID, location_id: uuid.UUID
) -> StockSnapshot | None:
    return db.scalar(
        select(StockSnapshot)
        .where(
            StockSnapshot.org_id == org_id,
            StockSnapshot.product_id == product_id,
            StockSnapshot.location_id == location_id,
            StockSnapshot.is_reversed.is_(False),
        )
        .order_by(StockSnapshot.as_of_at.desc())
    )


def _open_inbound_lines(
    db: Session,
    org_id: uuid.UUID,
    product_id: uuid.UUID,
    location_id: uuid.UUID,
    delay_days: int = 0,
    delayed_supplier_id: uuid.UUID | None = None,
) -> list[InboundLine]:
    rows = db.execute(
        select(POLine, PurchaseOrder)
        .join(PurchaseOrder, PurchaseOrder.id == POLine.purchase_order_id)
        .where(
            POLine.org_id == org_id,
            POLine.product_id == product_id,
            PurchaseOrder.location_id == location_id,
            POLine.is_reversed.is_(False),
            PurchaseOrder.is_reversed.is_(False),
            PurchaseOrder.status.in_(["draft", "confirmed", "partially_received"]),
        )
    ).all()
    out: list[InboundLine] = []
    for pol, po in rows:
        extra = delay_days if (delayed_supplier_id is None or po.supplier_id == delayed_supplier_id) else 0
        out.append(
            InboundLine(
                po_number=po.po_number,
                po_line_ref=pol.po_line_ref,
                ordered_qty=Decimal(pol.ordered_qty),
                received_qty=Decimal(pol.received_qty),
                cancelled_qty=Decimal(pol.cancelled_qty),
                already_in_stock_qty=Decimal(pol.already_in_stock_qty),
                expected_arrival_date=pol.expected_arrival_date + timedelta(days=extra),
                confirmed=bool(pol.is_confirmed),
                unit=pol.unit,
                unit_conversion_factor=Decimal(pol.unit_conversion_factor),
            )
        )
    return out


def _build_replenishment_core(
    db: Session,
    org: Organisation,
    *,
    location_codes: list[str] | None = None,
    service_target: float | None = None,
    promo_uplift_pct: float = 0.0,
    supplier_delay_days: int = 0,
    delayed_supplier_code: str | None = None,
    lead_time_multiplier: float = 1.0,
    as_of_date_override: date | None = None,
) -> tuple[
    list[ReplenishmentSkuInput],
    list[SupplierPolicyInput],
    dict[tuple[str, str], dict[str, Any]],
    date,
    dict[str, Any],
]:
    products_by_id = {
        p.id: p
        for p in db.scalars(select(Product).where(Product.org_id == org.id)).all()
    }
    locs_q = select(Location).where(Location.org_id == org.id, Location.is_active.is_(True))
    if location_codes:
        locs_q = locs_q.where(Location.code.in_(location_codes))
    locations_by_id = {loc.id: loc for loc in db.scalars(locs_q).all()}

    latest_snaps: dict[tuple[uuid.UUID, uuid.UUID], StockSnapshot] = {}
    for s in db.scalars(
        select(StockSnapshot)
        .where(StockSnapshot.org_id == org.id, StockSnapshot.is_reversed.is_(False))
        .order_by(StockSnapshot.as_of_at.desc())
    ).all():
        latest_snaps.setdefault((s.product_id, s.location_id), s)

    order_pairs = db.execute(
        select(OrderLine.product_id, OrderLine.location_id)
        .where(OrderLine.org_id == org.id, OrderLine.is_reversed.is_(False))
        .distinct()
    ).all()

    pairs = _assemble_sku_location_pairs(
        products_by_id, locations_by_id, latest_snaps.keys(), order_pairs
    )

    suppliers = list(
        db.scalars(select(Supplier).where(Supplier.org_id == org.id, Supplier.is_active.is_(True))).all()
    )
    sup_by_id = {s.id: s for s in suppliers}
    delayed_sup_id = next(
        (s.id for s in suppliers if delayed_supplier_code and s.code == delayed_supplier_code),
        None,
    )

    sup_policies: list[SupplierPolicyInput] = []
    for sup in suppliers:
        if sup.currency != org.currency:
            raise AppError(
                422,
                "CURRENCY_MISMATCH",
                f"Supplier {sup.code} currency '{sup.currency}' does not match '{org.currency}'.",
            )
        extra = (
            supplier_delay_days
            if (delayed_supplier_code is None or sup.code == delayed_supplier_code)
            else 0
        )
        eff_lt = max(0, int(round(sup.lead_time_days * lead_time_multiplier)) + extra)
        sup_policies.append(
            SupplierPolicyInput(
                supplier_code=sup.code,
                supplier_name=sup.name,
                currency=sup.currency,
                min_order_value_minor=sup.min_order_value_minor,
                landed_charge_minor=sup.landed_charge_minor,
                calendar_type=CalendarType(sup.calendar_type),
                lead_time_days=eff_lt,
            )
        )

    latest_fc_run = db.scalar(
        select(ForecastRun)
        .where(ForecastRun.org_id == org.id, ForecastRun.status == "completed")
        .order_by(ForecastRun.created_at.desc())
    )

    primary_sp_by_prod: dict[uuid.UUID, SupplierProduct] = {}
    costed_prod_ids: set[uuid.UUID] = set()
    for link in db.scalars(
        select(SupplierProduct)
        .where(SupplierProduct.org_id == org.id)
        .order_by(SupplierProduct.is_primary.desc())
    ).all():
        primary_sp_by_prod.setdefault(link.product_id, link)
        if link.unit_cost_minor is not None:
            costed_prod_ids.add(link.product_id)

    active_products = [p for p in products_by_id.values() if p.status == "active"]
    missing_cost_skus = [p.sku for p in active_products if p.id not in costed_prod_ids]
    readiness = _format_data_readiness(
        has_sales=len(order_pairs) > 0,
        has_stock=len(latest_snaps) > 0,
        has_any_costed=len(costed_prod_ids) > 0,
        active_count=len(active_products),
        missing_cost_skus=missing_cost_skus,
    )

    policy_by_pair: dict[tuple[uuid.UUID, uuid.UUID], StockPolicy] = {
        (p.product_id, p.location_id): p
        for p in db.scalars(select(StockPolicy).where(StockPolicy.org_id == org.id)).all()
    }

    preds_by_pair: dict[tuple[uuid.UUID, uuid.UUID], list[ForecastPrediction]] = {}
    if latest_fc_run is not None:
        for pr in db.scalars(
            select(ForecastPrediction)
            .where(
                ForecastPrediction.org_id == org.id,
                ForecastPrediction.run_id == latest_fc_run.id,
            )
            .order_by(ForecastPrediction.target_date.asc())
        ).all():
            preds_by_pair.setdefault((pr.product_id, pr.location_id), []).append(pr)

    bo_by_pair: dict[tuple[uuid.UUID, uuid.UUID], Decimal] = {}
    for bo in db.scalars(
        select(Backorder).where(
            Backorder.org_id == org.id,
            Backorder.status == "open",
            Backorder.is_reserved.is_(False),
        )
    ).all():
        key = (bo.product_id, bo.location_id)
        bo_by_pair[key] = bo_by_pair.get(key, _ZERO) + Decimal(bo.quantity)

    inbound_by_pair: dict[tuple[uuid.UUID, uuid.UUID], list[InboundLine]] = {}
    for pol, po in db.execute(
        select(POLine, PurchaseOrder)
        .join(PurchaseOrder, PurchaseOrder.id == POLine.purchase_order_id)
        .where(
            POLine.org_id == org.id,
            POLine.is_reversed.is_(False),
            PurchaseOrder.is_reversed.is_(False),
            PurchaseOrder.status.in_(["draft", "confirmed", "partially_received"]),
        )
    ).all():
        extra = (
            supplier_delay_days
            if (delayed_sup_id is None or po.supplier_id == delayed_sup_id)
            else 0
        )
        inbound_by_pair.setdefault((pol.product_id, po.location_id), []).append(
            InboundLine(
                po_number=po.po_number,
                po_line_ref=pol.po_line_ref,
                ordered_qty=Decimal(pol.ordered_qty),
                received_qty=Decimal(pol.received_qty),
                cancelled_qty=Decimal(pol.cancelled_qty),
                already_in_stock_qty=Decimal(pol.already_in_stock_qty),
                expected_arrival_date=pol.expected_arrival_date + timedelta(days=extra),
                confirmed=bool(pol.is_confirmed),
                unit=pol.unit,
                unit_conversion_factor=Decimal(pol.unit_conversion_factor),
            )
        )

    lines_by_pair: dict[tuple[uuid.UUID, uuid.UUID], list[OrderLine]] = {}
    returns_by_pair: dict[tuple[uuid.UUID, uuid.UUID], list[Return]] = {}
    if latest_fc_run is None or len(preds_by_pair) < len(pairs):
        for ol in db.scalars(
            select(OrderLine)
            .where(OrderLine.org_id == org.id, OrderLine.is_reversed.is_(False))
            .order_by(OrderLine.sale_date.asc())
        ).all():
            lines_by_pair.setdefault((ol.product_id, ol.location_id), []).append(ol)
        for ret in db.scalars(
            select(Return).where(Return.org_id == org.id, Return.is_reversed.is_(False))
        ).all():
            returns_by_pair.setdefault((ret.product_id, ret.location_id), []).append(ret)

    items: list[ReplenishmentSkuInput] = []
    meta_map: dict[tuple[str, str], dict[str, Any]] = {}
    today = as_of_date_override or _workspace_today(org)

    for prod, loc in pairs:
        if prod.currency != org.currency:
            raise AppError(
                422,
                "CURRENCY_MISMATCH",
                f"Product {prod.sku} currency '{prod.currency}' does not match '{org.currency}'.",
            )
        pair_key = (prod.id, loc.id)
        snap = latest_snaps.get(pair_key)
        as_of_date = snap.as_of_date if snap is not None else today

        sp = primary_sp_by_prod.get(prod.id)
        sup = sup_by_id.get(sp.supplier_id) if sp else None
        cal_type = CalendarType(sup.calendar_type) if sup else CalendarType.CALENDAR_DAYS
        base_lt = (
            sp.lead_time_days_override
            if sp and sp.lead_time_days_override is not None
            else (sup.lead_time_days if sup else 7)
        )
        extra_d = (
            supplier_delay_days
            if (delayed_supplier_code is None or (sup and sup.code == delayed_supplier_code))
            else 0
        )
        eff_lt = max(0, int(round(base_lt * lead_time_multiplier)) + extra_d)

        policy = policy_by_pair.get(pair_key)
        review_r = (
            policy.review_interval_days
            if policy and policy.review_interval_days is not None
            else org.review_interval_days
        )
        horizon_h = max(1, eff_lt + review_r)
        proj_dates = build_projection_dates(
            as_of_date=as_of_date,
            horizon_days=horizon_h,
            calendar_type=cal_type,
            working_days_mask=MON_TO_SAT_MASK,
            use_india_holidays=org.use_india_holidays,
        )

        # Pull latest persisted forecast predictions or run deterministic forecast_sku on the fly
        preds = preds_by_pair.get(pair_key, [])
        if preds:
            p50_map = {p.target_date: Decimal(p.p50) for p in preds}
            fallback = Decimal(preds[-1].p50)
            daily_vec = [p50_map.get(d, fallback) for d in proj_dates]
            prot_q = (
                Decimal(preds[0].protection_period_quantile)
                if preds[0].protection_period_quantile is not None
                else None
            )
            fc_res: SkuForecastResult | None = None
        else:
            obs: list[SalesObservation] = [
                SalesObservation(
                    business_date=ol.sale_date,
                    quantity=Decimal(ol.quantity),
                    unit=prod.base_unit,
                    status=ol.status,
                    is_promo=ol.is_promo,
                    stockout_censored=ol.stockout_censored,
                )
                for ol in lines_by_pair.get(pair_key, [])
            ]
            for ret in returns_by_pair.get(pair_key, []):
                obs.append(
                    SalesObservation(
                        business_date=ret.return_date,
                        quantity=Decimal(ret.quantity),
                        unit=prod.base_unit,
                        status="returned",
                    )
                )
            future_promos: list[date] = []
            if policy and policy.promo_dates_json:
                for d_str in policy.promo_dates_json:
                    try:
                        future_promos.append(date.fromisoformat(str(d_str)))
                    except ValueError:
                        continue
            f_in = ForecastSkuInput(
                sku=prod.sku,
                location_code=loc.code,
                category=prod.category,
                base_unit=prod.base_unit,
                status=prod.status,
                observations=obs,
                manual_daily_forecast=(
                    Decimal(policy.manual_daily_forecast)
                    if policy and policy.manual_daily_forecast is not None
                    else None
                ),
                promo_uplift_pct=Decimal(policy.promo_uplift_pct) if policy else _ZERO,
                future_promo_dates=future_promos,
            )
            fc_res = forecast_sku(
                f_in,
                cutoff_date=as_of_date,
                horizon_days=max(horizon_h, 30),
                use_india_holidays=org.use_india_holidays,
            )
            p50_map = {pt.target_date: pt.p50 for pt in fc_res.points}
            fallback = fc_res.points[-1].p50 if fc_res.points else _ZERO
            daily_vec = [p50_map.get(d, fallback) for d in proj_dates]
            prot_q = fc_res.protection_period_quantile

        uplift_mult = Decimal(str(max(0.0, 1.0 + promo_uplift_pct / 100.0)))
        daily_vec = [
            (v * uplift_mult).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            for v in daily_vec
        ]
        if prot_q is not None:
            prot_q = (prot_q * uplift_mult).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        open_bo = bo_by_pair.get(pair_key, _ZERO)

        unit_margin_minor = None
        if prod.selling_price_minor is not None and sp and sp.unit_cost_minor is not None:
            base_cost = int(round(sp.unit_cost_minor / float(sp.unit_conversion_factor)))
            unit_margin_minor = max(0, prod.selling_price_minor - base_cost)

        inbound = inbound_by_pair.get(pair_key, [])

        eff_service = (
            service_target
            if service_target is not None
            else float(
                policy.service_level_target
                if policy and policy.service_level_target is not None
                else org.service_level_target
            )
        )
        r_in = ReplenishmentSkuInput(
            sku=prod.sku,
            product_name=prod.name,
            location_code=loc.code,
            supplier_code=sup.code if sup else None,
            supplier_name=sup.name if sup else None,
            currency=org.currency,
            base_unit=prod.base_unit,
            purchase_unit=sp.purchase_unit if sp else prod.base_unit,
            unit_conversion_factor=Decimal(sp.unit_conversion_factor) if sp else Decimal("1"),
            as_of_date=as_of_date,
            physical_on_hand=Decimal(snap.physical_on_hand) if snap else _ZERO,
            reserved_units=Decimal(snap.reserved_units) if snap else _ZERO,
            unavailable_units=Decimal(snap.unavailable_units) if snap else _ZERO,
            unreserved_backorders=open_bo,
            lead_time_days=eff_lt,
            review_interval_days=review_r,
            calendar_type=cal_type,
            explicit_safety_stock=(
                Decimal(policy.explicit_safety_stock)
                if policy and policy.explicit_safety_stock is not None
                else None
            ),
            service_target=eff_service,
            moq_units=Decimal(sp.moq_units) if sp else Decimal("1"),
            pack_size_units=Decimal(sp.pack_size_units) if sp else Decimal("1"),
            unit_cost_minor=sp.unit_cost_minor if sp else None,
            landed_charge_per_unit_minor=sp.landed_charge_per_unit_minor if sp else 0,
            unit_margin_minor=unit_margin_minor,
            priority_weight=float(prod.priority_weight),
            shelf_life_days=prod.shelf_life_days,
            daily_demand_forecast=daily_vec,
            protection_period_quantile_demand=prot_q,
            inbound_lines=inbound,
        )
        items.append(r_in)
        meta_map[(prod.sku, loc.code)] = {
            "product": prod,
            "location": loc,
            "supplier": sup,
            "snapshot": snap,
            "forecast_preds": preds,
            "forecast_result": fc_res,
            "daily_p50": daily_vec[0] if daily_vec else _ZERO,
        }

    return items, sup_policies, meta_map, today, readiness


def _build_replenishment_inputs(
    db: Session,
    org: Organisation,
    *,
    location_codes: list[str] | None = None,
    service_target: float | None = None,
    promo_uplift_pct: float = 0.0,
    supplier_delay_days: int = 0,
    delayed_supplier_code: str | None = None,
    lead_time_multiplier: float = 1.0,
    as_of_date_override: date | None = None,
) -> tuple[
    list[ReplenishmentSkuInput],
    list[SupplierPolicyInput],
    dict[tuple[str, str], dict[str, Any]],
    date,
]:
    items, sup_policies, meta_map, today, _readiness = _build_replenishment_core(
        db,
        org,
        location_codes=location_codes,
        service_target=service_target,
        promo_uplift_pct=promo_uplift_pct,
        supplier_delay_days=supplier_delay_days,
        delayed_supplier_code=delayed_supplier_code,
        lead_time_multiplier=lead_time_multiplier,
        as_of_date_override=as_of_date_override,
    )
    return items, sup_policies, meta_map, today


def build_tenant_overview(
    db: Session,
    org: Organisation,
    *,
    location_code: str | None = None,
    supplier_code: str | None = None,
    category: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    """Build `/api/v1/overview` using real DB state + domain replenishment engine."""
    loc_filter = [location_code] if location_code else None
    items, sup_policies, meta_map, today, readiness = _build_replenishment_core(
        db, org, location_codes=loc_filter
    )
    plan_res = optimize_purchase_plan(
        ConstrainedPlanInput(currency=org.currency, budget_minor=None, items=items, suppliers=sup_policies),
        use_india_holidays=org.use_india_holidays,
    )

    unresolved_issues = int(
        db.scalar(
            select(func.count(ImportRowIssue.id)).where(
                ImportRowIssue.org_id == org.id, ImportRowIssue.is_resolved.is_(False)
            )
        )
        or 0
    )

    stock_value_minor = 0
    skus_known_cost = 0
    skus_missing_cost = 0
    at_risk = 0
    rec_spend = 0
    rec_count = 0
    stale_snaps = 0
    needs_attention: list[dict[str, Any]] = []
    risk_by_sup: dict[str, dict[str, Any]] = {}
    last_sync_at: datetime | None = None

    for line in plan_res.lines:
        meta = meta_map[(line.sku, line.location_code)]
        prod: Product = meta["product"]
        snap: StockSnapshot | None = meta["snapshot"]
        if supplier_code and line.supplier_code != supplier_code:
            continue
        if category and prod.category != category:
            continue
        if status and line.status_flag.value != status:
            continue

        if snap is not None:
            if last_sync_at is None or snap.as_of_at > last_sync_at:
                last_sync_at = snap.as_of_at
            snap_dt = snap.as_of_at.replace(tzinfo=None)
            if (utcnow().replace(tzinfo=None) - snap_dt).total_seconds() > 48 * 3600:
                stale_snaps += 1

        if line.unit_cost_minor is None:
            skus_missing_cost += 1
        else:
            skus_known_cost += 1
            stock_value_minor += int(round(float(max(_ZERO, line.available_stock)) * line.unit_cost_minor))

        if line.expedite_or_transfer:
            at_risk += 1
        if line.recommended_order_qty > _ZERO and line.line_cost_minor > 0:
            rec_spend += line.line_cost_minor
            rec_count += 1

        sup_key = line.supplier_code or "UNASSIGNED"
        if sup_key not in risk_by_sup:
            risk_by_sup[sup_key] = {
                "supplier_code": line.supplier_code or "UNASSIGNED",
                "supplier_name": line.supplier_name or "Unassigned Supplier",
                "at_risk_skus": 0,
                "spend_minor": 0,
            }
        if line.expedite_or_transfer:
            risk_by_sup[sup_key]["at_risk_skus"] += 1
        risk_by_sup[sup_key]["spend_minor"] += line.line_cost_minor

        if line.expedite_or_transfer or line.status_flag in (
            RecommendationStatus.BLOCKED_MISSING_COST,
            RecommendationStatus.DEFERRED,
            RecommendationStatus.INFEASIBLE,
        ):
            days_to_shortage = (
                max(0, line.first_unmet_day - 1) if line.first_unmet_day is not None else None
            )
            needs_attention.append(
                {
                    "sku": line.sku,
                    "product_name": line.product_name,
                    "location_code": line.location_code,
                    "supplier_name": line.supplier_name,
                    "available_stock": str(line.available_stock),
                    "days_to_shortage": days_to_shortage,
                    "earliest_shortfall_date": (
                        line.earliest_shortfall_date.isoformat()
                        if line.earliest_shortfall_date
                        else None
                    ),
                    "uncovered_units": str(line.uncovered_units),
                    "recommended_order_qty": str(line.recommended_order_qty),
                    "line_cost_minor": line.line_cost_minor,
                    "status_flag": line.status_flag.value,
                    "reason": (
                        f"Projected stockout day {line.first_unmet_day}"
                        if line.expedite_or_transfer
                        else "Missing supplier purchase cost"
                        if line.status_flag == RecommendationStatus.BLOCKED_MISSING_COST
                        else "Action required"
                    ),
                }
            )

    needs_attention.sort(
        key=lambda x: (
            x["days_to_shortage"] if x["days_to_shortage"] is not None else 9999,
            -(x["line_cost_minor"] or 0),
            x["sku"],
        )
    )
    return {
        "is_sample": False,
        "as_of_date": today.isoformat(),
        "last_sync_at": last_sync_at.isoformat() if last_sync_at else None,
        "currency": org.currency,
        "kpis": {
            "stock_value_minor": stock_value_minor,
            "skus_with_known_cost": skus_known_cost,
            "skus_missing_cost": skus_missing_cost,
            "skus_at_risk_before_delivery": at_risk,
            "recommended_purchase_spend_minor": rec_spend,
            "recommended_sku_count": rec_count,
            "unresolved_data_issues": unresolved_issues + skus_missing_cost,
            "stale_snapshot_count": stale_snaps,
        },
        "data_readiness": {
            "has_sales_history": readiness["has_sales_history"],
            "has_stock_snapshot": readiness["has_stock_snapshot"],
            "has_supplier_costs": readiness["has_supplier_costs"],
            "has_open_pos_or_confirmed_none": readiness["has_open_pos_or_confirmed_none"],
            "can_approve_purchase_plan": readiness["can_approve_purchase_plan"],
            "blocking_reasons": readiness["blocking_reasons"],
        },
        "needs_attention": needs_attention[:10],
        "risk_by_supplier": list(risk_by_sup.values()),
        "filter_options": {
            "locations": sorted({m["location"].code for m in meta_map.values()}),
            "suppliers": [
                {"code": v["supplier_code"], "name": v["supplier_name"]}
                for v in risk_by_sup.values()
                if v["supplier_code"] != "UNASSIGNED"
            ],
            "categories": sorted({m["product"].category for m in meta_map.values()}),
        },
    }


def build_tenant_inventory(
    db: Session,
    org: Organisation,
    *,
    search: str | None = None,
    location_code: str | None = None,
    supplier_code: str | None = None,
    category: str | None = None,
    status: str | None = None,
    sort_by: str = "days_to_shortage",
    sort_dir: str = "asc",
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    """Build `/api/v1/inventory` paginated inventory & replenishment status list."""
    items, sup_policies, meta_map, today = _build_replenishment_inputs(
        db, org, location_codes=[location_code] if location_code else None
    )
    plan_res = optimize_purchase_plan(
        ConstrainedPlanInput(currency=org.currency, budget_minor=None, items=items, suppliers=sup_policies),
        use_india_holidays=org.use_india_holidays,
    )
    search_q = search.strip().lower() if search else None
    rows: list[dict[str, Any]] = []

    for r_in, line in zip(items, plan_res.lines, strict=True):
        meta = meta_map[(line.sku, line.location_code)]
        prod: Product = meta["product"]
        snap: StockSnapshot | None = meta["snapshot"]
        if supplier_code and line.supplier_code != supplier_code:
            continue
        if category and prod.category != category:
            continue
        if status and line.status_flag.value != status:
            continue
        if search_q and search_q not in line.sku.lower() and search_q not in prod.name.lower():
            continue

        is_stale = False
        if snap is not None:
            is_stale = (
                utcnow().replace(tzinfo=None) - snap.as_of_at.replace(tzinfo=None)
            ).total_seconds() > 48 * 3600

        next_receipt = min(
            (
                po.expected_arrival_date
                for po in r_in.inbound_lines
                if po.confirmed and po.expected_arrival_date > today
            ),
            default=None,
        )
        exceptions: list[str] = []
        if line.expedite_or_transfer and line.first_unmet_day is not None:
            exceptions.append(f"Early shortage Day {line.first_unmet_day}")
        if line.later_inbound > _ZERO:
            exceptions.append("Later PO arriving beyond horizon")
        if line.status_flag == RecommendationStatus.BLOCKED_MISSING_COST:
            exceptions.append("Missing unit cost")
        if is_stale:
            exceptions.append("Snapshot >48h stale")

        rows.append(
            {
                "sku": line.sku,
                "product_name": line.product_name,
                "category": prod.category,
                "location_code": line.location_code,
                "supplier_code": line.supplier_code,
                "supplier_name": line.supplier_name,
                "base_unit": prod.base_unit,
                "as_of_at": snap.as_of_at.isoformat() if snap else None,
                "is_stale": is_stale,
                "physical_on_hand": str(r_in.physical_on_hand),
                "reserved_units": str(r_in.reserved_units),
                "unavailable_units": str(r_in.unavailable_units),
                "available_stock": str(line.available_stock),
                "eligible_inbound": str(line.eligible_inbound),
                "later_inbound": str(line.later_inbound),
                "next_receipt_date": next_receipt.isoformat() if next_receipt else None,
                "daily_demand_p50": str(meta["daily_p50"]),
                "stock_cover_days": line.stock_cover_days,
                "recommended_order_qty": str(line.recommended_order_qty),
                "line_cost_minor": line.line_cost_minor,
                "unit_cost_minor": line.unit_cost_minor,
                "status_flag": line.status_flag.value,
                "exceptions": exceptions,
            }
        )

    reverse = sort_dir.lower() == "desc"
    rows.sort(
        key=lambda item: (
            item["stock_cover_days"] is None,
            item["stock_cover_days"] if item["stock_cover_days"] is not None else 999999.0,
            item["sku"],
        )
        if sort_by == "days_to_shortage"
        else (str(item.get(sort_by, "")), item["sku"]),
        reverse=reverse,
    )
    total = len(rows)
    start = max(0, (max(1, page) - 1) * max(1, page_size))
    return {
        "currency": org.currency,
        "as_of_date": today.isoformat(),
        "total": total,
        "page": max(1, page),
        "page_size": max(1, page_size),
        "items": rows[start : start + max(1, page_size)],
    }


def build_tenant_sku_projection(
    db: Session,
    org: Organisation,
    sku: str,
    *,
    location_code: str | None = None,
    horizon_days: int = 30,
    granularity: str = "daily",
) -> dict[str, Any]:
    """Build `/api/v1/inventory/{sku}/projection` for a tenant SKU."""
    prod = db.scalar(select(Product).where(Product.org_id == org.id, Product.sku == sku))
    if prod is None:
        raise AppError(404, "NOT_FOUND", f"SKU '{sku}' not found.")

    loc_filter = [location_code] if location_code else None
    items, sup_policies, meta_map, today = _build_replenishment_inputs(
        db, org, location_codes=loc_filter
    )
    r_in = next((it for it in items if it.sku == sku), None)
    if r_in is None:
        raise AppError(404, "NOT_FOUND", f"No projection context found for SKU '{sku}'.")

    rep_res = project_sku_replenishment(r_in, use_india_holidays=org.use_india_holidays)
    meta = meta_map[(r_in.sku, r_in.location_code)]
    loc: Location = meta["location"]

    f_in = _build_forecast_input_for_pair(db, org, prod, loc)
    f_res = forecast_sku(
        f_in,
        cutoff_date=r_in.as_of_date,
        horizon_days=horizon_days,
        granularity=granularity,
        use_india_holidays=org.use_india_holidays,
    )

    sold_by_d: dict[date, Decimal] = {}
    ret_by_d: dict[date, Decimal] = {}
    promo_d: set[date] = set()
    stockout_d: set[date] = set()
    for obs in f_in.observations:
        if obs.status == "sold":
            sold_by_d[obs.business_date] = sold_by_d.get(obs.business_date, _ZERO) + obs.quantity
            if obs.is_promo:
                promo_d.add(obs.business_date)
            if obs.stockout_censored:
                stockout_d.add(obs.business_date)
        elif obs.status == "returned":
            ret_by_d[obs.business_date] = ret_by_d.get(obs.business_date, _ZERO) + obs.quantity

    history = [
        {
            "date": d.isoformat(),
            "actual_sales": str(sold_by_d[d]),
            "returns": str(ret_by_d.get(d, _ZERO)),
            "is_promo": d in promo_d,
            "stockout_censored": d in stockout_d,
        }
        for d in sorted(sold_by_d.keys())[-60:]
    ]

    return {
        "sku": prod.sku,
        "product_name": prod.name,
        "location_code": loc.code,
        "currency": org.currency,
        "cutoff_date": r_in.as_of_date.isoformat(),
        "horizon_days": horizon_days,
        "history": history,
        "forecast": [
            {
                "date": pt.target_date.isoformat(),
                "p10": str(pt.p10) if pt.p10 is not None else None,
                "p50": str(pt.p50),
                "p90": str(pt.p90) if pt.p90 is not None else None,
            }
            for pt in f_res.points
        ],
        "daily_ledger": [
            {
                "day_index": pt.day_index,
                "date": pt.calendar_date.isoformat(),
                "opening_stock": str(pt.opening_stock),
                "receipts_arriving": str(pt.receipts_arriving),
                "demand": str(pt.demand),
                "closing_stock": str(pt.closing_stock),
                "unmet_demand": str(pt.unmet_demand),
            }
            for pt in rep_res.daily_ledger
        ],
        "replenishment": rep_res.model_dump(mode="json"),
        "explanation": f_res.explanation.model_dump(mode="json"),
        "audit_history": [],
    }


def serialize_constrained_plan_result(
    plan_res: ConstrainedPlanResult,
    *,
    plan_id: str,
    version: int,
    name: str,
    status: str,
    stale_reason: str | None,
    scenario_inputs: dict[str, Any],
    review_decisions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Serialize `ConstrainedPlanResult` (used by `/sample/planner/simulate`) to API plan schema."""
    funded_lines = sum(1 for ln in plan_res.lines if ln.recommended_order_qty > _ZERO)
    deferred_lines = sum(
        1 for ln in plan_res.lines if ln.status_flag == RecommendationStatus.DEFERRED
    )
    expedite_lines = sum(1 for ln in plan_res.lines if ln.expedite_or_transfer)
    blocked_lines = sum(
        1 for ln in plan_res.lines if ln.status_flag == RecommendationStatus.BLOCKED_MISSING_COST
    )

    return {
        "id": plan_id,
        "version": version,
        "name": name,
        "currency": plan_res.currency,
        "budget_minor": plan_res.budget_minor,
        "status": status,
        "stale_reason": stale_reason,
        "solver_used": plan_res.solver_used,
        "is_feasible": plan_res.is_feasible,
        "infeasibility_reason": plan_res.infeasibility_reason,
        "totals": {
            "unconstrained_cost_minor": plan_res.total_unconstrained_cost_minor,
            "funded_cost_minor": plan_res.total_funded_cost_minor,
            "remaining_budget_minor": plan_res.remaining_budget_minor,
            "funded_lines": funded_lines,
            "deferred_lines": deferred_lines,
            "expedite_lines": expedite_lines,
            "blocked_missing_cost_lines": blocked_lines,
        },
        "scenario_inputs": scenario_inputs,
        "lines": [
            {
                "id": f"sim-{ln.sku}-{ln.location_code}",
                "sku": ln.sku,
                "product_name": ln.product_name,
                "location_code": ln.location_code,
                "supplier_code": ln.supplier_code,
                "supplier_name": ln.supplier_name,
                "available_stock": str(ln.available_stock),
                "eligible_inbound": str(ln.eligible_inbound),
                "later_inbound": str(ln.later_inbound),
                "horizon_days": ln.horizon_days,
                "target_stock": str(ln.target_stock),
                "raw_need": str(ln.raw_need_base),
                "unconstrained_order_qty": str(ln.unconstrained_order_qty),
                "recommended_order_qty": str(ln.recommended_order_qty),
                "override_qty": None,
                "override_reason": None,
                "pack_size": str(ln.pack_size_units),
                "moq": str(ln.moq_units),
                "unit_cost_minor": ln.unit_cost_minor,
                "line_cost_minor": ln.line_cost_minor,
                "stock_cover_days": ln.stock_cover_days,
                "earliest_shortfall_date": (
                    ln.earliest_shortfall_date.isoformat()
                    if ln.earliest_shortfall_date
                    else None
                ),
                "uncovered_units": str(ln.uncovered_units),
                "latest_order_date": (
                    ln.latest_feasible_order_date.isoformat()
                    if ln.latest_feasible_order_date
                    else None
                ),
                "status_flag": ln.status_flag.value,
                "explanation": ln.explanation,
            }
            for ln in plan_res.lines
        ],
        "review_decisions": review_decisions or [],
    }


def serialize_db_plan(db: Session, plan: Any) -> dict[str, Any]:
    """Serialize persisted `PlanningRun` + `RecommendationLine`s + `ReviewDecision`s."""
    rows = db.execute(
        select(RecommendationLine, Product, Location, Supplier)
        .join(Product, Product.id == RecommendationLine.product_id)
        .join(Location, Location.id == RecommendationLine.location_id)
        .outerjoin(Supplier, Supplier.id == RecommendationLine.supplier_id)
        .where(RecommendationLine.plan_id == plan.id)
        .order_by(Product.sku.asc(), Location.code.asc())
    ).all()

    decisions = db.execute(
        select(ReviewDecision, Profile)
        .outerjoin(Profile, Profile.id == ReviewDecision.actor_user_id)
        .where(ReviewDecision.plan_id == plan.id)
        .order_by(ReviewDecision.created_at.asc())
    ).all()

    lines_out: list[dict[str, Any]] = []
    funded_lines = 0
    deferred_lines = 0
    expedite_lines = 0
    blocked_lines = 0
    for rec, prod, loc, sup in rows:
        eff_qty = Decimal(rec.override_qty if rec.override_qty is not None else rec.recommended_order_qty)
        if eff_qty > _ZERO:
            funded_lines += 1
        if rec.status_flag == RecommendationStatus.DEFERRED.value:
            deferred_lines += 1
        if rec.status_flag == RecommendationStatus.EXPEDITE_OR_TRANSFER.value:
            expedite_lines += 1
        if rec.status_flag == RecommendationStatus.BLOCKED_MISSING_COST.value:
            blocked_lines += 1

        lines_out.append(
            {
                "id": str(rec.id),
                "sku": prod.sku,
                "product_name": prod.name,
                "location_code": loc.code,
                "supplier_code": sup.code if sup else None,
                "supplier_name": sup.name if sup else None,
                "available_stock": str(rec.available_stock),
                "eligible_inbound": str(rec.eligible_inbound),
                "later_inbound": str(rec.later_inbound),
                "horizon_days": rec.horizon_days,
                "target_stock": str(rec.target_stock),
                "raw_need": str(rec.raw_need),
                "unconstrained_order_qty": str(rec.unconstrained_order_qty),
                "recommended_order_qty": str(rec.recommended_order_qty),
                "override_qty": str(rec.override_qty) if rec.override_qty is not None else None,
                "override_reason": rec.override_reason,
                "pack_size": str(rec.pack_size),
                "moq": str(rec.moq),
                "unit_cost_minor": rec.unit_cost_minor,
                "line_cost_minor": rec.line_cost_minor,
                "stock_cover_days": float(rec.stock_cover_days)
                if rec.stock_cover_days is not None
                else None,
                "earliest_shortfall_date": (
                    rec.earliest_shortfall_date.isoformat()
                    if rec.earliest_shortfall_date
                    else None
                ),
                "uncovered_units": str(rec.uncovered_units),
                "latest_order_date": (
                    rec.latest_order_date.isoformat() if rec.latest_order_date else None
                ),
                "status_flag": rec.status_flag,
                "explanation": rec.explanation_json,
            }
        )

    return {
        "id": str(plan.id),
        "version": plan.version,
        "name": plan.name,
        "currency": plan.currency,
        "budget_minor": plan.budget_minor,
        "status": plan.status,
        "stale_reason": plan.stale_reason,
        "solver_used": plan.solver_used,
        "is_feasible": plan.is_feasible,
        "infeasibility_reason": plan.infeasibility_reason,
        "created_by": str(plan.created_by_user_id) if plan.created_by_user_id else None,
        "submitted_by": str(plan.submitted_by_user_id) if plan.submitted_by_user_id else None,
        "totals": {
            "unconstrained_cost_minor": plan.unconstrained_cost_minor,
            "funded_cost_minor": plan.funded_cost_minor,
            "remaining_budget_minor": plan.remaining_budget_minor,
            "funded_lines": funded_lines,
            "deferred_lines": deferred_lines,
            "expedite_lines": expedite_lines,
            "blocked_missing_cost_lines": blocked_lines,
        },
        "scenario_inputs": plan.scenario_inputs_json,
        "lines": lines_out,
        "review_decisions": [
            {
                "id": str(dec.id),
                "plan_version": dec.plan_version,
                "decision": dec.decision,
                "actor_email": prof.email if prof else None,
                "policy_rule": dec.policy_rule,
                "comment": dec.comment,
                "created_at": dec.created_at.isoformat(),
            }
            for dec, prof in decisions
        ],
    }
