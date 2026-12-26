"""Golden acceptance tests (Cases 01-14, 17, 18) and domain edge cases for StockMind."""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from app.contracts import (
    CalendarType,
    ConfidenceLevel,
    ConstrainedPlanInput,
    DemandSegment,
    ForecastSkuInput,
    InboundLine,
    RecommendationStatus,
    ReplenishmentSkuInput,
    SalesObservation,
    SampleScenarioRequest,
    SupplierPolicyInput,
)
from app.domain.calendar import (
    MON_TO_FRI_MASK,
    MON_TO_SAT_MASK,
    add_supplier_days,
    build_business_calendar,
    is_india_holiday,
)
from app.domain.exceptions import CurrencyMismatchError, UnitMismatchError
from app.domain.replenishment import (
    compute_available_stock,
    compute_po_outstanding,
    project_sku_replenishment,
)
from app.domain.sample_store import (
    DEFAULT_SAMPLE_AS_OF_DATE,
    generate_sample_store,
    get_sample_forecast_lab,
    get_sample_inventory,
    get_sample_overview,
    get_sample_sku_projection,
    get_sample_suppliers,
    simulate_sample_scenario,
)
from app.forecasting.engine import compute_metrics, forecast_sku
from app.optimization.planner import optimize_purchase_plan

_FIXTURES_PATH = Path(__file__).resolve().parents[3] / "fixtures" / "golden_cases.json"
_GOLDEN = {c["id"]: c for c in json.loads(_FIXTURES_PATH.read_text(encoding="utf-8"))["cases"]}
_AS_OF = date(2026, 12, 21)


def _make_case_item(case_id: str, **overrides: object) -> ReplenishmentSkuInput:
    c = _GOLDEN[case_id]
    l_days = int(overrides.pop("lead_time_days", c.get("lead_time_days", 7)))
    r_days = int(overrides.pop("review_interval_days", c.get("review_interval_days", 7)))
    h_days = l_days + r_days
    daily = Decimal(str(c.get("daily_demand", 10)))
    inbound = [
        InboundLine(
            po_number=f"PO-{case_id}",
            po_line_ref=str(idx + 1),
            ordered_qty=Decimal(str(inb["qty"])),
            expected_arrival_date=_AS_OF + timedelta(days=int(inb["due_day"])),
            confirmed=bool(inb.get("confirmed", True)),
        )
        for idx, inb in enumerate(c.get("inbound", []))
    ]
    payload: dict[str, object] = {
        "sku": f"GOLDEN-{case_id}",
        "product_name": c["name"],
        "location_code": "BLR-WH1",
        "supplier_code": "SUP-1",
        "supplier_name": "Golden Supplier",
        "as_of_date": _AS_OF,
        "physical_on_hand": Decimal(str(c.get("physical_on_hand", 0))),
        "reserved_units": Decimal(str(c.get("reserved", 0))),
        "unavailable_units": Decimal(str(c.get("unavailable", 0))),
        "lead_time_days": l_days,
        "review_interval_days": r_days,
        "explicit_safety_stock": Decimal(str(c.get("safety_stock", 20))),
        "moq_units": Decimal(str(c.get("moq", 1))),
        "pack_size_units": Decimal(str(c.get("pack_size", 1))),
        "unit_cost_minor": 10000,
        "daily_demand_forecast": [daily] * h_days,
        "inbound_lines": inbound,
    }
    payload.update(overrides)
    return ReplenishmentSkuInput(**payload)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Golden Cases 01 - 14
# ---------------------------------------------------------------------------


def test_golden_case_01_basic_reorder() -> None:
    exp = _GOLDEN["01"]["expected"]
    res = project_sku_replenishment(_make_case_item("01"))
    assert res.target_stock == Decimal(str(exp["target"]))
    assert res.available_stock == Decimal(str(exp["available"]))
    assert res.recommended_order_qty == Decimal(str(exp["recommended_order_qty"]))
    assert res.status_flag == RecommendationStatus.OK


def test_golden_case_02_inbound_within_horizon() -> None:
    exp = _GOLDEN["02"]["expected"]
    res = project_sku_replenishment(_make_case_item("02"))
    assert res.eligible_inbound == Decimal(str(exp["eligible_inbound"]))
    assert res.later_inbound == Decimal(str(exp["later_inbound"]))
    assert res.recommended_order_qty == Decimal(str(exp["recommended_order_qty"]))


def test_golden_case_03_inbound_outside_horizon() -> None:
    exp = _GOLDEN["03"]["expected"]
    res = project_sku_replenishment(_make_case_item("03"))
    assert res.eligible_inbound == Decimal(str(exp["eligible_inbound"]))
    assert res.later_inbound == Decimal(str(exp["later_inbound"]))
    assert res.recommended_order_qty == Decimal(str(exp["recommended_order_qty"]))


def test_golden_case_04_pack_and_moq_rounding_up() -> None:
    exp = _GOLDEN["04"]["expected"]
    res = project_sku_replenishment(_make_case_item("04"))
    assert res.raw_need_purchase == Decimal(str(exp["raw_need"]))
    assert res.recommended_order_qty == Decimal(str(exp["recommended_order_qty"]))
    assert res.recommended_order_qty - res.raw_need_purchase == Decimal(
        str(exp["extra_units_over_raw_need"])
    )


def test_golden_case_05_moq_then_pack_multiple() -> None:
    exp = _GOLDEN["05"]["expected"]
    res = project_sku_replenishment(_make_case_item("05"))
    assert res.raw_need_purchase == Decimal(str(exp["raw_need"]))
    assert res.recommended_order_qty == Decimal(str(exp["recommended_order_qty"]))


def test_golden_case_06_zero_need_no_order_even_with_moq() -> None:
    exp = _GOLDEN["06"]["expected"]
    res = project_sku_replenishment(_make_case_item("06"))
    assert res.raw_need_purchase == Decimal(str(exp["raw_need"]))
    assert res.recommended_order_qty == Decimal(str(exp["recommended_order_qty"]))
    assert res.packs_ordered == 0
    assert res.status_flag == RecommendationStatus.ZERO_NEED


def test_golden_case_07_disjoint_reserved_and_unavailable() -> None:
    c = _GOLDEN["07"]
    avail = compute_available_stock(
        physical_on_hand=Decimal(str(c["physical_on_hand"])),
        reserved=Decimal(str(c["reserved"])),
        unavailable=Decimal(str(c["unavailable"])),
        unreserved_backorders=Decimal("0"),
    )
    assert avail == Decimal(str(c["expected"]["available"]))
    # Verify net_already_subtracted=True never double-subtracts.
    avail_net = compute_available_stock(
        physical_on_hand=avail,
        reserved=Decimal(str(c["reserved"])),
        unavailable=Decimal(str(c["unavailable"])),
        unreserved_backorders=Decimal("0"),
        net_already_subtracted=True,
    )
    assert avail_net == Decimal(str(c["expected"]["available"]))


def test_golden_case_08_interim_shortage_before_inbound() -> None:
    exp = _GOLDEN["08"]["expected"]
    res = project_sku_replenishment(_make_case_item("08"))
    assert res.first_unmet_day == exp["first_unmet_day"]
    assert res.expedite_or_transfer is exp["expedite_or_transfer"]
    assert res.uncovered_units == Decimal(str(exp["uncovered_units_before_day_6"]))
    assert res.earliest_shortfall_date == _AS_OF + timedelta(days=exp["first_unmet_day"])
    assert res.latest_feasible_order_date is not None
    assert res.status_flag == RecommendationStatus.EXPEDITE_OR_TRANSFER


def test_golden_case_09_partial_receipt_and_cancellation_no_double_count() -> None:
    c = _GOLDEN["09"]
    outstanding = compute_po_outstanding(
        ordered_qty=Decimal(str(c["po_ordered"])),
        received_qty=Decimal(str(c["po_received_in_snapshot"])),
        cancelled_qty=Decimal(str(c["po_cancelled"])),
        already_in_stock_qty=Decimal("0"),
    )
    assert outstanding == Decimal(str(c["expected"]["outstanding"]))
    # Also ensure already_in_stock_qty reduces outstanding without dropping below 0.
    assert compute_po_outstanding(
        Decimal("60"), Decimal("25"), Decimal("5"), Decimal("10")
    ) == Decimal("20")
    assert compute_po_outstanding(
        Decimal("60"), Decimal("50"), Decimal("20"), Decimal("10")
    ) == Decimal("0")


def test_golden_case_10_lead_time_doubles_from_7_to_14() -> None:
    c = _GOLDEN["10"]
    exp = c["expected"]
    before = project_sku_replenishment(_make_case_item("10", lead_time_days=c["lead_time_before"]))
    after = project_sku_replenishment(_make_case_item("10", lead_time_days=c["lead_time_after"]))
    assert before.raw_need_base == Decimal(str(exp["raw_need_before"]))
    assert after.raw_need_base == Decimal(str(exp["raw_need_after"]))
    assert before.expedite_or_transfer is False
    assert after.expedite_or_transfer is exp["shortage_before_delivery"]
    assert after.first_unmet_day == exp["first_unmet_day_after"]


def test_golden_case_11_budget_knapsack_picks_best_feasible() -> None:
    c = _GOLDEN["11"]
    exp = c["expected"]
    items = [
        ReplenishmentSkuInput(
            sku=cand["sku"],
            product_name=cand["sku"],
            location_code="BLR-WH1",
            supplier_code="SUP-1",
            supplier_name="Golden Supplier",
            as_of_date=_AS_OF,
            physical_on_hand=Decimal("0"),
            lead_time_days=0,
            review_interval_days=1,
            explicit_safety_stock=Decimal("0"),
            moq_units=Decimal("1"),
            pack_size_units=Decimal("1"),
            unit_cost_minor=cand["pack_cost_minor"],
            priority_weight=float(cand["benefit_score"]),
            daily_demand_forecast=[Decimal("1")],
        )
        for cand in c["candidates"]
    ]
    for force_fallback in (False, True):
        plan = optimize_purchase_plan(
            ConstrainedPlanInput(currency="INR", budget_minor=c["budget_minor"], items=items),
            force_greedy_fallback=force_fallback,
        )
        funded = [ln.sku for ln in plan.lines if ln.recommended_order_qty > 0]
        deferred = [ln.sku for ln in plan.lines if ln.status_flag == RecommendationStatus.DEFERRED]
        assert funded == exp["funded_skus"]
        assert deferred == exp["deferred_skus"]
        assert plan.remaining_budget_minor == exp["remaining_budget_minor"]
        assert plan.is_feasible is True
        assert plan.solver_used == (
            "deterministic_greedy_fallback" if force_fallback else "highs_milp"
        )


def test_golden_case_12_budget_insufficient_for_single_pack() -> None:
    c = _GOLDEN["12"]
    exp = c["expected"]
    cand = c["candidates"][0]
    item = ReplenishmentSkuInput(
        sku=cand["sku"],
        product_name=cand["sku"],
        location_code="BLR-WH1",
        supplier_code="SUP-1",
        supplier_name="Golden Supplier",
        as_of_date=_AS_OF,
        physical_on_hand=Decimal("0"),
        lead_time_days=0,
        review_interval_days=1,
        explicit_safety_stock=Decimal("0"),
        moq_units=Decimal("1"),
        pack_size_units=Decimal("1"),
        unit_cost_minor=cand["pack_cost_minor"],
        priority_weight=float(cand["benefit_score"]),
        daily_demand_forecast=[Decimal("1")],
    )
    plan = optimize_purchase_plan(
        ConstrainedPlanInput(currency="INR", budget_minor=c["budget_minor"], items=[item])
    )
    funded = [ln.sku for ln in plan.lines if ln.recommended_order_qty > 0]
    assert funded == exp["funded_skus"]
    assert plan.remaining_budget_minor == exp["remaining_budget_minor"]
    assert plan.is_feasible is False
    assert plan.infeasibility_reason is not None
    assert plan.lines[0].status_flag in (
        RecommendationStatus.INFEASIBLE,
        RecommendationStatus.DEFERRED,
    )


def test_golden_case_13_all_zero_actual_demand_metrics() -> None:
    c = _GOLDEN["13"]
    m = compute_metrics(c["actual"], c["forecast"])
    assert m["wape"] is None
    assert m["mae"] == pytest.approx(c["expected"]["mae"])


def test_golden_case_14_accuracy_and_signed_bias() -> None:
    c = _GOLDEN["14"]
    m = compute_metrics(c["actual"], c["forecast"])
    assert m["mae"] == pytest.approx(c["expected"]["mae"])
    assert m["wape"] == pytest.approx(c["expected"]["wape"])
    assert m["signed_bias"] == pytest.approx(c["expected"]["signed_mean_error"])


# ---------------------------------------------------------------------------
# Golden Cases 17 & 18 + Leakage / Cold-Start / Forecast Semantics
# ---------------------------------------------------------------------------


def test_golden_case_17_strict_cutoff_no_target_leakage() -> None:
    cutoff = date(2026, 11, 15)
    start = date(2026, 9, 15)
    base_obs = [
        SalesObservation(
            business_date=start + timedelta(days=i),
            quantity=Decimal(str(12 + (i % 7))),
            unit="pack",
        )
        for i in range((cutoff - start).days + 1)
    ]
    future_poison = [
        SalesObservation(
            business_date=cutoff + timedelta(days=1),
            quantity=Decimal("999999"),
            unit="pack",
            is_promo=True,
        ),
        SalesObservation(
            business_date=cutoff + timedelta(days=5),
            quantity=Decimal("0"),
            unit="pack",
            stockout_censored=True,
        ),
    ]
    inp_clean = ForecastSkuInput(
        sku="NO-LEAK-1",
        location_code="BLR-WH1",
        base_unit="pack",
        observations=base_obs,
    )
    inp_with_future = ForecastSkuInput(
        sku="NO-LEAK-1",
        location_code="BLR-WH1",
        base_unit="pack",
        observations=base_obs + future_poison,
    )
    res_clean = forecast_sku(inp_clean, cutoff_date=cutoff, horizon_days=14)
    res_future = forecast_sku(inp_with_future, cutoff_date=cutoff, horizon_days=14)
    assert res_clean.model_dump_json() == res_future.model_dump_json()


def test_golden_case_18_cold_start_low_confidence_and_hidden_intervals() -> None:
    cutoff = date(2026, 12, 21)
    obs_2d = [
        SalesObservation(business_date=cutoff - timedelta(days=1), quantity=Decimal("6")),
        SalesObservation(business_date=cutoff, quantity=Decimal("8")),
    ]
    res = forecast_sku(
        ForecastSkuInput(sku="NEW-2D", location_code="BLR-WH1", observations=obs_2d),
        cutoff_date=cutoff,
        horizon_days=14,
    )
    assert res.demand_segment == DemandSegment.COLD_START
    assert res.confidence_level in (ConfidenceLevel.LOW, ConfidenceLevel.INSUFFICIENT)
    assert res.protection_period_quantile is None
    assert all(pt.p10 is None and pt.p90 is None for pt in res.points)
    assert res.protection_period_p50 > Decimal("0")

    # Manual override on cold start sets MANUAL confidence while still hiding <14d intervals.
    res_manual = forecast_sku(
        ForecastSkuInput(
            sku="NEW-2D-MAN",
            location_code="BLR-WH1",
            observations=obs_2d,
            manual_daily_forecast=Decimal("10"),
        ),
        cutoff_date=cutoff,
        horizon_days=14,
    )
    assert res_manual.confidence_level == ConfidenceLevel.MANUAL
    assert res_manual.selected_model == "manual"
    assert res_manual.protection_period_quantile is None
    assert all(pt.p50 == Decimal("10.0000") for pt in res_manual.points)


def test_forecast_returns_cancellations_discontinued_and_intermittent() -> None:
    cutoff = date(2026, 12, 21)
    start = cutoff - timedelta(days=69)
    obs: list[SalesObservation] = []
    for i in range(70):
        d = start + timedelta(days=i)
        qty = Decimal("8") if i % 4 == 0 else Decimal("0")
        obs.append(SalesObservation(business_date=d, quantity=qty, status="sold"))
        if i % 10 == 0:
            obs.append(SalesObservation(business_date=d, quantity=Decimal("2"), status="returned"))
            obs.append(SalesObservation(business_date=d, quantity=Decimal("5"), status="cancelled"))

    inter_res = forecast_sku(
        ForecastSkuInput(sku="SPARE-1", location_code="BLR-WH1", observations=obs),
        cutoff_date=cutoff,
        horizon_days=14,
    )
    assert inter_res.demand_segment == DemandSegment.INTERMITTENT
    assert inter_res.selected_model in ("croston_sba", "tsb", "trailing_ma", "seasonal_naive")
    assert inter_res.explanation.returns_excluded_units == Decimal("14")
    assert inter_res.protection_period_quantile is not None
    assert inter_res.protection_period_quantile >= inter_res.protection_period_p50

    disc_res = forecast_sku(
        ForecastSkuInput(
            sku="OLD-1",
            location_code="BLR-WH1",
            status="discontinued",
            observations=obs,
        ),
        cutoff_date=cutoff,
        horizon_days=14,
    )
    assert disc_res.demand_segment == DemandSegment.DISCONTINUED
    assert disc_res.protection_period_p50 == Decimal("0")
    assert all(pt.p50 == Decimal("0") for pt in disc_res.points)


# ---------------------------------------------------------------------------
# Calendar, Zero-Forecast, Missing-Cost, Shelf-Life, Supplier MOV, Validation
# ---------------------------------------------------------------------------


def test_india_calendar_vs_working_days() -> None:
    # 2026-08-15 is Independence Day (Saturday), 2026-08-16 is Sunday.
    assert is_india_holiday(date(2026, 8, 15)) is True
    cal = build_business_calendar(
        date(2026, 8, 14),
        date(2026, 8, 18),
        working_days_mask=MON_TO_SAT_MASK,
        use_india_holidays=True,
    )
    assert cal == [date(2026, 8, 14), date(2026, 8, 17), date(2026, 8, 18)]

    cal_fri = build_business_calendar(
        date(2026, 8, 14),
        date(2026, 8, 18),
        working_days_mask=MON_TO_FRI_MASK,
        use_india_holidays=False,
    )
    assert cal_fri == [date(2026, 8, 14), date(2026, 8, 17), date(2026, 8, 18)]

    assert add_supplier_days(date(2026, 8, 14), 1, CalendarType.CALENDAR_DAYS) == date(2026, 8, 15)
    assert add_supplier_days(
        date(2026, 8, 14),
        1,
        CalendarType.WORKING_DAYS,
        working_days_mask=MON_TO_SAT_MASK,
        use_india_holidays=True,
    ) == date(2026, 8, 17)


def test_zero_forecast_missing_cost_and_shelf_life() -> None:
    zero_item = _make_case_item(
        "01",
        physical_on_hand=Decimal("0"),
        explicit_safety_stock=None,
        daily_demand_forecast=[Decimal("0")] * 14,
    )
    zero_res = project_sku_replenishment(zero_item)
    assert zero_res.stock_cover_days is None
    assert zero_res.recommended_order_qty == Decimal("0")
    assert zero_res.status_flag == RecommendationStatus.ZERO_NEED

    missing_cost_item = _make_case_item("01", unit_cost_minor=None)
    mc_res = project_sku_replenishment(missing_cost_item)
    assert mc_res.status_flag == RecommendationStatus.BLOCKED_MISSING_COST
    assert mc_res.line_cost_minor == 0
    mc_plan = optimize_purchase_plan(
        ConstrainedPlanInput(currency="INR", budget_minor=500000, items=[missing_cost_item])
    )
    assert mc_plan.lines[0].status_flag == RecommendationStatus.BLOCKED_MISSING_COST
    assert mc_plan.lines[0].recommended_order_qty == Decimal("0")
    assert mc_plan.lines[0].line_cost_minor == 0

    perishable = _make_case_item(
        "01",
        physical_on_hand=Decimal("70"),
        lead_time_days=7,
        review_interval_days=7,
        explicit_safety_stock=Decimal("20"),
        shelf_life_days=5,
    )
    perish_res = project_sku_replenishment(perishable)
    # Max sellable through L+S = 12 days * 10 = 120; 120 - 70 = 50 (capped vs 90 uncapped).
    assert perish_res.raw_need_base == Decimal("50")
    assert perish_res.explanation["shelf_life_capped"] is True


def test_supplier_min_order_value_and_currency_unit_guards() -> None:
    items = [
        ReplenishmentSkuInput(
            sku="S1-A",
            product_name="S1-A",
            location_code="BLR-WH1",
            supplier_code="SUP-MOV",
            supplier_name="MOV Supplier",
            as_of_date=_AS_OF,
            physical_on_hand=Decimal("0"),
            lead_time_days=0,
            review_interval_days=1,
            explicit_safety_stock=Decimal("0"),
            moq_units=Decimal("1"),
            pack_size_units=Decimal("1"),
            unit_cost_minor=20000,
            priority_weight=50.0,
            daily_demand_forecast=[Decimal("2")],  # max 2 packs = 40000 < MOV 50000 if 1 line
        ),
        ReplenishmentSkuInput(
            sku="S1-B",
            product_name="S1-B",
            location_code="BLR-WH1",
            supplier_code="SUP-MOV",
            supplier_name="MOV Supplier",
            as_of_date=_AS_OF,
            physical_on_hand=Decimal("0"),
            lead_time_days=0,
            review_interval_days=1,
            explicit_safety_stock=Decimal("0"),
            moq_units=Decimal("1"),
            pack_size_units=Decimal("1"),
            unit_cost_minor=30000,
            priority_weight=60.0,
            daily_demand_forecast=[Decimal("1")],
        ),
    ]
    sup = SupplierPolicyInput(
        supplier_code="SUP-MOV",
        supplier_name="MOV Supplier",
        min_order_value_minor=60000,
        landed_charge_minor=5000,
    )
    plan = optimize_purchase_plan(
        ConstrainedPlanInput(
            currency="INR",
            budget_minor=100000,
            items=items,
            suppliers=[sup],
        )
    )
    assert plan.is_feasible is True
    line_spend = sum(ln.line_cost_minor for ln in plan.lines)
    assert line_spend >= 60000
    assert plan.total_funded_cost_minor == line_spend + 5000
    assert plan.total_funded_cost_minor <= 100000

    with pytest.raises(CurrencyMismatchError):
        optimize_purchase_plan(
            ConstrainedPlanInput(
                currency="USD",
                budget_minor=100000,
                items=items,
            )
        )

    with pytest.raises(UnitMismatchError):
        project_sku_replenishment(
            _make_case_item(
                "01",
                base_unit="kg",
                purchase_unit="litre",
                unit_conversion_factor=Decimal("1"),
            )
        )


def test_calibrated_quantile_weekly_granularity_working_days_inbound_and_greedy_timeout() -> None:
    # Volatile 56-day history to verify calibrated cumulative protection quantile < naive sum.
    cutoff = date(2026, 12, 21)
    start = cutoff - timedelta(days=55)
    obs = []
    for i in range(56):
        d = start + timedelta(days=i)
        qty = Decimal(str(15 + (i % 7) * 2 + (8 if i % 11 == 0 else -4)))
        obs.append(
            SalesObservation(
                business_date=d,
                quantity=qty,
                stockout_censored=(i == 40),
            )
        )
    # Add an isolated non-promo outlier spike.
    obs[20] = SalesObservation(business_date=start + timedelta(days=20), quantity=Decimal("120"))

    f_in = ForecastSkuInput(sku="VOL-1", location_code="BLR-WH1", observations=obs)
    daily_res = forecast_sku(f_in, cutoff_date=cutoff, horizon_days=14, granularity="daily")
    weekly_res = forecast_sku(f_in, cutoff_date=cutoff, horizon_days=14, granularity="weekly")

    assert len(weekly_res.points) == 2
    assert daily_res.explanation.stockout_days_flagged == 1
    assert len(daily_res.explanation.outlier_dates) >= 1
    assert daily_res.protection_period_quantile is not None
    naive_sum_p90_spread = sum(
        (pt.p90 - pt.p50) for pt in daily_res.points if pt.p90 is not None
    )
    calibrated_spread = daily_res.protection_period_quantile - daily_res.protection_period_p50
    assert calibrated_spread < naive_sum_p90_spread

    # Working-day replenishment: Sat Dec 19, Sun Dec 20 skipped, Sun receipt -> Mon Dec 21.
    wd_item = ReplenishmentSkuInput(
        sku="WD-INB",
        product_name="Working Day Item",
        location_code="BLR-WH1",
        supplier_code="SUP-DECCAN",
        supplier_name="Deccan",
        as_of_date=date(2026, 12, 19),
        physical_on_hand=Decimal("20"),
        lead_time_days=2,
        review_interval_days=2,
        calendar_type=CalendarType.WORKING_DAYS,
        explicit_safety_stock=Decimal("10"),
        unit_cost_minor=10000,
        daily_demand_forecast=[Decimal("10")] * 4,
        inbound_lines=[
            InboundLine(
                po_number="PO-WD",
                po_line_ref="1",
                ordered_qty=Decimal("15"),
                expected_arrival_date=date(2026, 12, 20),  # Sunday -> maps to Mon Dec 21 (Day 1)
                confirmed=True,
            )
        ],
    )
    wd_res = project_sku_replenishment(wd_item, working_days_mask=MON_TO_SAT_MASK)
    assert wd_res.eligible_inbound == Decimal("15")
    assert wd_res.daily_ledger[1].calendar_date == date(2026, 12, 21)
    assert wd_res.daily_ledger[1].receipts_arriving == Decimal("15")

    # solver_timeout_ms=0 triggers deterministic_greedy_fallback.
    fallback_plan = optimize_purchase_plan(
        ConstrainedPlanInput(
            currency="INR",
            budget_minor=100000,
            items=[_make_case_item("01", unit_cost_minor=5000)],
            solver_timeout_ms=0,
        )
    )
    assert fallback_plan.solver_used == "deterministic_greedy_fallback"
    assert fallback_plan.total_funded_cost_minor <= 100000


# ---------------------------------------------------------------------------
# Sample Store Determinism & Scenario Tests
# ---------------------------------------------------------------------------


def test_sample_store_determinism_and_scenarios() -> None:
    ds1 = generate_sample_store()
    ds2 = generate_sample_store()
    assert len(ds1.records) == 30
    assert len({r.location_code for r in ds1.records}) == 2
    assert len(ds1.suppliers) == 3
    assert ds1.data_version == ds2.data_version
    assert [r.sku for r in ds1.records] == [r.sku for r in ds2.records]

    segments = {r.forecast_result.demand_segment for r in ds1.records}
    assert DemandSegment.STEADY in segments
    assert DemandSegment.SEASONAL in segments
    assert DemandSegment.INTERMITTENT in segments
    assert DemandSegment.COLD_START in segments
    assert DemandSegment.DISCONTINUED in segments

    statuses = {r.baseline_replenishment.status_flag for r in ds1.records}
    assert RecommendationStatus.BLOCKED_MISSING_COST in statuses
    assert RecommendationStatus.EXPEDITE_OR_TRANSFER in statuses
    assert RecommendationStatus.ZERO_NEED in statuses

    ov = get_sample_overview()
    assert ov["is_sample"] is True
    assert ov["kpis"]["skus_missing_cost"] == 2
    assert ov["kpis"]["skus_with_known_cost"] == 28

    inv = get_sample_inventory(page=1, page_size=25)
    assert inv["total"] == 30
    assert len(inv["items"]) == 25

    proj = get_sample_sku_projection("KM-TEA-250")
    assert proj is not None
    assert len(proj["forecast"]) == 30
    assert len(proj["daily_ledger"]) >= 15

    lab = get_sample_forecast_lab()
    assert len(lab["models"]) >= 3

    sup_info = get_sample_suppliers()
    assert len(sup_info["suppliers"]) == 3

    base_sim = simulate_sample_scenario(
        SampleScenarioRequest(budget_inr=250000.0, as_of_date=DEFAULT_SAMPLE_AS_OF_DATE)
    )
    delay_sim = simulate_sample_scenario(
        SampleScenarioRequest(
            budget_inr=250000.0,
            supplier_delay_days=5,
            delayed_supplier_code="SUP-NILGIRI",
            promo_uplift_pct=15.0,
            as_of_date=DEFAULT_SAMPLE_AS_OF_DATE,
        )
    )
    assert base_sim.total_funded_cost_minor <= 25000000
    assert delay_sim.total_funded_cost_minor <= 25000000
    assert delay_sim.total_unconstrained_cost_minor > base_sim.total_unconstrained_cost_minor
