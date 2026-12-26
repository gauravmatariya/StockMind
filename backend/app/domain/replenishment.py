"""Inventory replenishment, daily closing stock ledger, and order-sizing engine."""

from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Any

from app.contracts import (
    DailyProjectionPoint,
    InboundLine,
    RecommendationStatus,
    ReplenishmentLineResult,
    ReplenishmentSkuInput,
)
from app.domain.calendar import (
    MON_TO_SAT_MASK,
    add_supplier_days,
    build_projection_dates,
)
from app.domain.exceptions import UnitMismatchError

_ZERO = Decimal("0")
_ONE = Decimal("1")

_MASS_UNITS = {"kg", "g", "gm", "gram", "grams", "mg", "lb", "oz"}
_VOLUME_UNITS = {"l", "litre", "liter", "litres", "liters", "ml"}
_LITRE_SYNONYMS = {"l", "litre", "liter", "litres", "liters"}
_GRAM_SYNONYMS = {"g", "gm", "gram", "grams"}
_COUNT_SYNONYMS = {"unit", "units", "pcs", "piece", "pieces", "ea", "each"}


def _norm_unit(unit: str) -> str:
    return unit.strip().lower()


def _units_equivalent(u1: str, u2: str) -> bool:
    a, b = _norm_unit(u1), _norm_unit(u2)
    if a == b:
        return True
    if a in _LITRE_SYNONYMS and b in _LITRE_SYNONYMS:
        return True
    if a in _GRAM_SYNONYMS and b in _GRAM_SYNONYMS:
        return True
    if a in _COUNT_SYNONYMS and b in _COUNT_SYNONYMS:
        return True
    return False


def _validate_unit_pair(
    source_unit: str,
    target_unit: str,
    conversion_factor: Decimal,
    *,
    allow_count_to_measure_with_factor: bool = True,
) -> None:
    if conversion_factor <= _ZERO:
        raise UnitMismatchError(
            f"unit_conversion_factor must be positive (got {conversion_factor} "
            f"for {source_unit} -> {target_unit})."
        )
    if _units_equivalent(source_unit, target_unit):
        return
    src = _norm_unit(source_unit)
    tgt = _norm_unit(target_unit)
    if (src in _MASS_UNITS and tgt in _VOLUME_UNITS) or (
        src in _VOLUME_UNITS and tgt in _MASS_UNITS
    ):
        raise UnitMismatchError(
            f"Incompatible physical units '{source_unit}' and '{target_unit}' "
            "cannot be converted silently."
        )
    if conversion_factor == _ONE:
        if (src in _MASS_UNITS and tgt in _MASS_UNITS) or (
            src in _VOLUME_UNITS and tgt in _VOLUME_UNITS
        ):
            raise UnitMismatchError(
                f"Unit scale mismatch '{source_unit}' vs '{target_unit}' with conversion_factor=1."
            )
        if not allow_count_to_measure_with_factor and (
            (src in _MASS_UNITS | _VOLUME_UNITS) != (tgt in _MASS_UNITS | _VOLUME_UNITS)
        ):
            raise UnitMismatchError(
                f"Unmapped unit conversion '{source_unit}' -> '{target_unit}' "
                "with conversion_factor=1."
            )


def _ceil_packs(qty: Decimal, pack_size: Decimal) -> int:
    if qty <= _ZERO:
        return 0
    if pack_size <= _ZERO:
        raise ValueError(f"pack_size_units must be positive (got {pack_size}).")
    packs = int((qty / pack_size).to_integral_value(rounding=ROUND_CEILING))
    while packs > 1 and Decimal(packs - 1) * pack_size >= qty:
        packs -= 1
    while Decimal(packs) * pack_size < qty:
        packs += 1
    return packs


def compute_available_stock(
    physical_on_hand: Decimal,
    reserved: Decimal,
    unavailable: Decimal,
    unreserved_backorders: Decimal,
    net_already_subtracted: bool = False,
) -> Decimal:
    """Compute available-to-sell stock without double-subtracting reserved/unavailable."""
    if net_already_subtracted:
        return physical_on_hand - unreserved_backorders
    net_on_hand = max(_ZERO, physical_on_hand - reserved - unavailable)
    return net_on_hand - unreserved_backorders


def compute_po_outstanding(
    ordered_qty: Decimal,
    received_qty: Decimal,
    cancelled_qty: Decimal,
    already_in_stock_qty: Decimal,
) -> Decimal:
    """Compute remaining open PO quantity avoiding double-counting receipts/stock."""
    outstanding = ordered_qty - received_qty - cancelled_qty - already_in_stock_qty
    return max(_ZERO, outstanding)


def _resolve_inbound_base_qty(line: InboundLine, item: ReplenishmentSkuInput) -> Decimal:
    outstanding_line_unit = compute_po_outstanding(
        ordered_qty=line.ordered_qty,
        received_qty=line.received_qty,
        cancelled_qty=line.cancelled_qty,
        already_in_stock_qty=line.already_in_stock_qty,
    )
    if _units_equivalent(line.unit, item.base_unit):
        return outstanding_line_unit * line.unit_conversion_factor
    if _units_equivalent(line.unit, item.purchase_unit):
        factor = (
            line.unit_conversion_factor
            if line.unit_conversion_factor != _ONE
            else item.unit_conversion_factor
        )
        return outstanding_line_unit * factor
    _validate_unit_pair(
        line.unit,
        item.base_unit,
        line.unit_conversion_factor,
        allow_count_to_measure_with_factor=False,
    )
    if line.unit_conversion_factor == _ONE:
        raise UnitMismatchError(
            f"Inbound line unit '{line.unit}' does not match base_unit '{item.base_unit}' "
            f"or purchase_unit '{item.purchase_unit}' without an explicit conversion factor."
        )
    return outstanding_line_unit * line.unit_conversion_factor


def _compute_stock_cover_days(
    available_stock: Decimal,
    demand_h: list[Decimal],
    expected_demand_h: Decimal,
    horizon_days: int,
) -> float | None:
    if expected_demand_h <= _ZERO or horizon_days <= 0:
        return None
    if available_stock <= _ZERO:
        return 0.0
    remaining = available_stock
    cover = 0.0
    for d_qty in demand_h:
        if d_qty <= _ZERO:
            cover += 1.0
            continue
        if remaining <= d_qty:
            cover += float(remaining / d_qty)
            remaining = _ZERO
            break
        remaining -= d_qty
        cover += 1.0
    if remaining > _ZERO:
        avg_daily = expected_demand_h / Decimal(horizon_days)
        if avg_daily > _ZERO:
            cover += float(remaining / avg_daily)
    return round(cover, 2)


def _compute_shelf_life_target(
    item: ReplenishmentSkuInput,
    horizon_days: int,
    expected_demand_h: Decimal,
) -> Decimal | None:
    if item.shelf_life_days is None:
        return None
    if item.shelf_life_days <= 0:
        return _ZERO
    max_window_days = item.lead_time_days + item.shelf_life_days
    if horizon_days <= 0:
        return _ZERO
    avg_daily = expected_demand_h / Decimal(horizon_days)
    total = _ZERO
    for idx in range(max_window_days):
        if idx < len(item.daily_demand_forecast):
            total += max(_ZERO, item.daily_demand_forecast[idx])
        else:
            total += avg_daily
    return total


def project_sku_replenishment(
    item: ReplenishmentSkuInput,
    working_days_mask: int = MON_TO_SAT_MASK,
    use_india_holidays: bool = True,
) -> ReplenishmentLineResult:
    """Run deterministic daily-ledger replenishment projection and pack/MOQ sizing."""
    if item.lead_time_days < 0 or item.review_interval_days < 0:
        raise ValueError("lead_time_days and review_interval_days must be non-negative.")
    _validate_unit_pair(
        item.purchase_unit,
        item.base_unit,
        item.unit_conversion_factor,
        allow_count_to_measure_with_factor=True,
    )

    horizon_days = item.lead_time_days + item.review_interval_days
    if len(item.daily_demand_forecast) < horizon_days:
        raise ValueError(
            f"SKU {item.sku}: daily_demand_forecast length {len(item.daily_demand_forecast)} "
            f"is shorter than protection horizon H={horizon_days}."
        )

    demand_h = [max(_ZERO, item.daily_demand_forecast[i]) for i in range(horizon_days)]
    expected_demand_h = sum(demand_h, _ZERO)

    if item.explicit_safety_stock is not None:
        safety_stock_used = max(_ZERO, item.explicit_safety_stock)
        safety_source = "explicit_safety_stock"
    elif item.protection_period_quantile_demand is not None:
        safety_stock_used = max(_ZERO, item.protection_period_quantile_demand - expected_demand_h)
        safety_source = "calibrated_protection_period_quantile"
    else:
        safety_stock_used = _ZERO
        safety_source = "none"

    if expected_demand_h <= _ZERO and item.explicit_safety_stock is None:
        safety_stock_used = _ZERO

    target_stock = expected_demand_h + safety_stock_used
    shelf_life_cap_target = _compute_shelf_life_target(item, horizon_days, expected_demand_h)
    shelf_life_capped = False
    effective_target = target_stock
    if shelf_life_cap_target is not None and shelf_life_cap_target < target_stock:
        effective_target = shelf_life_cap_target
        shelf_life_capped = True

    available_stock = compute_available_stock(
        physical_on_hand=item.physical_on_hand,
        reserved=item.reserved_units,
        unavailable=item.unavailable_units,
        unreserved_backorders=item.unreserved_backorders,
        net_already_subtracted=item.net_already_subtracted,
    )

    projection_dates = build_projection_dates(
        as_of_date=item.as_of_date,
        horizon_days=horizon_days,
        calendar_type=item.calendar_type,
        working_days_mask=working_days_mask,
        use_india_holidays=use_india_holidays,
    )
    horizon_end_date = projection_dates[-1] if projection_dates else item.as_of_date

    receipts_by_day: dict[int, Decimal] = {}
    eligible_inbound = _ZERO
    later_inbound = _ZERO
    excluded_unconfirmed_units = _ZERO
    overdue_confirmed_units = _ZERO

    for line in item.inbound_lines:
        qty_base = _resolve_inbound_base_qty(line, item)
        if qty_base <= _ZERO:
            continue
        if not line.confirmed:
            excluded_unconfirmed_units += qty_base
            continue
        if line.expected_arrival_date <= item.as_of_date:
            overdue_confirmed_units += qty_base
            continue
        if line.expected_arrival_date > horizon_end_date:
            later_inbound += qty_base
            continue
        # Map arrival date onto the first projection day on/after expected_arrival_date.
        day_idx = next(
            (
                idx + 1
                for idx, d_date in enumerate(projection_dates)
                if d_date >= line.expected_arrival_date
            ),
            None,
        )
        if day_idx is None:
            later_inbound += qty_base
            continue
        receipts_by_day[day_idx] = receipts_by_day.get(day_idx, _ZERO) + qty_base
        eligible_inbound += qty_base

    # Build daily closing stock ledger: Day 0 = snapshot, Days 1..H = protection horizon.
    daily_ledger: list[DailyProjectionPoint] = [
        DailyProjectionPoint(
            day_index=0,
            calendar_date=item.as_of_date,
            opening_stock=available_stock,
            receipts_arriving=_ZERO,
            demand=_ZERO,
            closing_stock=available_stock,
            unmet_demand=max(_ZERO, -available_stock),
        )
    ]

    prev_closing = available_stock
    for day_idx in range(1, horizon_days + 1):
        d_date = projection_dates[day_idx - 1]
        receipts_d = receipts_by_day.get(day_idx, _ZERO)
        demand_d = demand_h[day_idx - 1]
        available_d = prev_closing + receipts_d
        if available_d >= demand_d:
            unmet_d = _ZERO
            closing_d = available_d - demand_d
        elif available_d >= _ZERO:
            unmet_d = demand_d - available_d
            closing_d = _ZERO
        else:
            unmet_d = demand_d
            closing_d = available_d

        daily_ledger.append(
            DailyProjectionPoint(
                day_index=day_idx,
                calendar_date=d_date,
                opening_stock=prev_closing,
                receipts_arriving=receipts_d,
                demand=demand_d,
                closing_stock=closing_d,
                unmet_demand=unmet_d,
            )
        )
        prev_closing = closing_d

    first_unmet_day = next(
        (pt.day_index for pt in daily_ledger[1:] if pt.unmet_demand > _ZERO),
        None,
    )
    earliest_shortfall_date = (
        projection_dates[first_unmet_day - 1] if first_unmet_day is not None else None
    )
    latest_feasible_order_date = (
        add_supplier_days(
            earliest_shortfall_date,
            -item.lead_time_days,
            item.calendar_type,
            working_days_mask=working_days_mask,
            use_india_holidays=use_india_holidays,
        )
        if earliest_shortfall_date is not None
        else None
    )

    expedite_or_transfer = (
        first_unmet_day is not None
        and item.lead_time_days > 0
        and first_unmet_day < item.lead_time_days
    )
    uncovered_units = (
        sum(
            (pt.unmet_demand for pt in daily_ledger if pt.day_index < item.lead_time_days),
            _ZERO,
        )
        if expedite_or_transfer
        else _ZERO
    )

    raw_need_base = max(_ZERO, effective_target - available_stock - eligible_inbound)
    if expected_demand_h <= _ZERO and item.explicit_safety_stock is None:
        raw_need_base = _ZERO

    raw_need_purchase = (
        raw_need_base / item.unit_conversion_factor if raw_need_base > _ZERO else _ZERO
    )

    if raw_need_base <= _ZERO:
        unconstrained_order_qty = _ZERO
        packs_ordered = 0
    else:
        qty_after_moq = max(raw_need_purchase, item.moq_units)
        packs_ordered = _ceil_packs(qty_after_moq, item.pack_size_units)
        unconstrained_order_qty = Decimal(packs_ordered) * item.pack_size_units

    recommended_order_qty = unconstrained_order_qty
    if item.unit_cost_minor is not None and recommended_order_qty > _ZERO:
        effective_unit_cost = item.unit_cost_minor + item.landed_charge_per_unit_minor
        line_cost_minor = int(
            (recommended_order_qty * Decimal(effective_unit_cost)).to_integral_value(
                rounding=ROUND_HALF_UP
            )
        )
    else:
        line_cost_minor = 0

    if raw_need_base <= _ZERO:
        status_flag = RecommendationStatus.ZERO_NEED
    elif item.unit_cost_minor is None:
        status_flag = RecommendationStatus.BLOCKED_MISSING_COST
    elif expedite_or_transfer:
        status_flag = RecommendationStatus.EXPEDITE_OR_TRANSFER
    else:
        status_flag = RecommendationStatus.OK

    stock_cover_days = _compute_stock_cover_days(
        available_stock=available_stock,
        demand_h=demand_h,
        expected_demand_h=expected_demand_h,
        horizon_days=horizon_days,
    )

    margin_bonus = 0.0
    if item.unit_margin_minor is not None and item.unit_cost_minor and item.unit_cost_minor > 0:
        margin_bonus = min(1.0, max(0.0, item.unit_margin_minor / item.unit_cost_minor)) * 0.25
    risk_bonus = 0.25 if expedite_or_transfer else 0.0
    priority_score = round(item.priority_weight * (1.0 + risk_bonus + margin_bonus), 4)

    explanation: dict[str, Any] = {
        "calendar_type": item.calendar_type.value,
        "lead_time_days": item.lead_time_days,
        "review_interval_days": item.review_interval_days,
        "safety_source": safety_source,
        "shelf_life_days": item.shelf_life_days,
        "shelf_life_capped": shelf_life_capped,
        "net_already_subtracted": item.net_already_subtracted,
        "excluded_unconfirmed_inbound_units": str(excluded_unconfirmed_units),
        "overdue_confirmed_inbound_units": str(overdue_confirmed_units),
        "extra_units_over_raw_need": str(
            max(_ZERO, unconstrained_order_qty - raw_need_purchase)
        ),
    }

    return ReplenishmentLineResult(
        sku=item.sku,
        product_name=item.product_name,
        location_code=item.location_code,
        supplier_code=item.supplier_code,
        supplier_name=item.supplier_name,
        currency=item.currency,
        as_of_date=item.as_of_date,
        horizon_days=horizon_days,
        available_stock=available_stock,
        eligible_inbound=eligible_inbound,
        later_inbound=later_inbound,
        expected_demand_h=expected_demand_h,
        safety_stock_used=safety_stock_used,
        target_stock=effective_target,
        raw_need_base=raw_need_base,
        raw_need_purchase=raw_need_purchase,
        unconstrained_order_qty=unconstrained_order_qty,
        recommended_order_qty=recommended_order_qty,
        packs_ordered=packs_ordered,
        pack_size_units=item.pack_size_units,
        moq_units=item.moq_units,
        unit_cost_minor=item.unit_cost_minor,
        line_cost_minor=line_cost_minor,
        stock_cover_days=stock_cover_days,
        expedite_or_transfer=expedite_or_transfer,
        earliest_shortfall_date=earliest_shortfall_date,
        first_unmet_day=first_unmet_day,
        uncovered_units=uncovered_units,
        latest_feasible_order_date=latest_feasible_order_date,
        priority_score=priority_score,
        status_flag=status_flag,
        daily_ledger=daily_ledger,
        explanation=explanation,
    )
