"""Hypothesis property-based tests for replenishment, optimization, and forecasting invariants."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from app.contracts import (
    ConstrainedPlanInput,
    ForecastSkuInput,
    InboundLine,
    RecommendationStatus,
    ReplenishmentSkuInput,
    SalesObservation,
    SupplierPolicyInput,
)
from app.domain.replenishment import project_sku_replenishment
from app.forecasting.engine import forecast_sku
from app.optimization.planner import optimize_purchase_plan

_AS_OF = date(2026, 12, 21)


@given(
    physical=st.integers(min_value=0, max_value=500),
    reserved=st.integers(min_value=0, max_value=80),
    unavailable=st.integers(min_value=0, max_value=50),
    backorders=st.integers(min_value=0, max_value=40),
    daily_demand=st.integers(min_value=0, max_value=40),
    lead_time=st.integers(min_value=1, max_value=14),
    review_interval=st.integers(min_value=1, max_value=14),
    safety_stock=st.integers(min_value=0, max_value=60),
    moq=st.integers(min_value=1, max_value=40),
    pack_size=st.integers(min_value=1, max_value=24),
    inbound_qty=st.integers(min_value=0, max_value=150),
    inbound_day=st.integers(min_value=1, max_value=35),
    confirmed=st.booleans(),
)
@settings(max_examples=80, deadline=None)
def test_replenishment_invariants(
    physical: int,
    reserved: int,
    unavailable: int,
    backorders: int,
    daily_demand: int,
    lead_time: int,
    review_interval: int,
    safety_stock: int,
    moq: int,
    pack_size: int,
    inbound_qty: int,
    inbound_day: int,
    confirmed: bool,
) -> None:
    horizon = lead_time + review_interval
    inbound = (
        [
            InboundLine(
                po_number="PO-PROP",
                po_line_ref="1",
                ordered_qty=Decimal(inbound_qty),
                expected_arrival_date=_AS_OF + timedelta(days=inbound_day),
                confirmed=confirmed,
            )
        ]
        if inbound_qty > 0
        else []
    )
    item = ReplenishmentSkuInput(
        sku="PROP-SKU",
        product_name="Prop Item",
        location_code="BLR-WH1",
        supplier_code="SUP-1",
        supplier_name="Supplier",
        as_of_date=_AS_OF,
        physical_on_hand=Decimal(physical),
        reserved_units=Decimal(reserved),
        unavailable_units=Decimal(unavailable),
        unreserved_backorders=Decimal(backorders),
        lead_time_days=lead_time,
        review_interval_days=review_interval,
        explicit_safety_stock=Decimal(safety_stock),
        moq_units=Decimal(moq),
        pack_size_units=Decimal(pack_size),
        unit_cost_minor=12500,
        daily_demand_forecast=[Decimal(daily_demand)] * horizon,
        inbound_lines=inbound,
    )
    res = project_sku_replenishment(item)

    assert res.raw_need_base >= Decimal("0")
    assert res.recommended_order_qty >= Decimal("0")
    assert res.packs_ordered >= 0
    assert res.line_cost_minor >= 0
    assert res.uncovered_units >= Decimal("0")
    assert res.recommended_order_qty == Decimal(res.packs_ordered) * Decimal(pack_size)

    if res.raw_need_base == Decimal("0"):
        assert res.recommended_order_qty == Decimal("0")
        assert res.packs_ordered == 0
        assert res.status_flag == RecommendationStatus.ZERO_NEED
    else:
        assert res.recommended_order_qty >= Decimal(moq)
        assert res.packs_ordered >= 1

    if daily_demand == 0:
        assert res.stock_cover_days is None


@given(
    budget_minor=st.integers(min_value=0, max_value=800000),
    costs=st.lists(st.integers(min_value=1000, max_value=120000), min_size=1, max_size=6),
    demands=st.lists(st.integers(min_value=0, max_value=20), min_size=1, max_size=6),
    moqs=st.lists(st.integers(min_value=1, max_value=8), min_size=1, max_size=6),
    packs=st.lists(st.integers(min_value=1, max_value=6), min_size=1, max_size=6),
    use_fallback=st.booleans(),
)
@settings(max_examples=60, deadline=None)
def test_optimization_budget_moq_pack_and_determinism(
    budget_minor: int,
    costs: list[int],
    demands: list[int],
    moqs: list[int],
    packs: list[int],
    use_fallback: bool,
) -> None:
    count = min(len(costs), len(demands), len(moqs), len(packs))
    items = []
    for idx in range(count):
        items.append(
            ReplenishmentSkuInput(
                sku=f"OPT-{idx}",
                product_name=f"Item {idx}",
                location_code="BLR-WH1",
                supplier_code="SUP-A" if idx % 2 == 0 else "SUP-B",
                supplier_name="Sup",
                as_of_date=_AS_OF,
                physical_on_hand=Decimal("5"),
                lead_time_days=3,
                review_interval_days=4,
                explicit_safety_stock=Decimal("5"),
                moq_units=Decimal(moqs[idx]),
                pack_size_units=Decimal(packs[idx]),
                unit_cost_minor=costs[idx],
                priority_weight=float(1 + idx),
                daily_demand_forecast=[Decimal(demands[idx])] * 7,
            )
        )

    sup_policies = [
        SupplierPolicyInput(
            supplier_code="SUP-A",
            supplier_name="Sup A",
            min_order_value_minor=0,
            landed_charge_minor=2000,
        ),
        SupplierPolicyInput(
            supplier_code="SUP-B",
            supplier_name="Sup B",
            min_order_value_minor=0,
            landed_charge_minor=0,
        ),
    ]
    plan_in = ConstrainedPlanInput(
        currency="INR",
        budget_minor=budget_minor,
        items=items,
        suppliers=sup_policies,
    )
    res1 = optimize_purchase_plan(plan_in, force_greedy_fallback=use_fallback)
    res2 = optimize_purchase_plan(plan_in, force_greedy_fallback=use_fallback)

    # Idempotent deterministic reruns.
    assert res1.model_dump_json() == res2.model_dump_json()
    # Budget ceiling respected strictly.
    assert res1.total_funded_cost_minor <= budget_minor
    assert res1.remaining_budget_minor == budget_minor - res1.total_funded_cost_minor

    for item, line in zip(items, res1.lines, strict=True):
        assert line.recommended_order_qty >= Decimal("0")
        assert line.recommended_order_qty == Decimal(line.packs_ordered) * item.pack_size_units
        if line.recommended_order_qty > Decimal("0"):
            assert line.recommended_order_qty >= item.moq_units


@given(
    past_vals=st.lists(st.integers(min_value=0, max_value=40), min_size=15, max_size=45),
    future_vals=st.lists(st.integers(min_value=0, max_value=50000), min_size=1, max_size=15),
)
@settings(max_examples=30, deadline=None)
def test_forecast_no_target_leakage_property(
    past_vals: list[int],
    future_vals: list[int],
) -> None:
    cutoff = date(2026, 11, 15)
    start = cutoff - timedelta(days=len(past_vals) - 1)
    past_obs = [
        SalesObservation(business_date=start + timedelta(days=i), quantity=Decimal(v))
        for i, v in enumerate(past_vals)
    ]
    future_obs = [
        SalesObservation(
            business_date=cutoff + timedelta(days=i + 1),
            quantity=Decimal(v),
            is_promo=bool(i % 2 == 0),
        )
        for i, v in enumerate(future_vals)
    ]
    r1 = forecast_sku(
        ForecastSkuInput(sku="PROP-F", location_code="BLR-WH1", observations=past_obs),
        cutoff_date=cutoff,
        horizon_days=14,
    )
    r2 = forecast_sku(
        ForecastSkuInput(
            sku="PROP-F", location_code="BLR-WH1", observations=past_obs + future_obs
        ),
        cutoff_date=cutoff,
        horizon_days=14,
    )
    assert r1.model_dump_json() == r2.model_dump_json()
