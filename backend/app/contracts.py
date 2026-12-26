"""Canonical typed domain contracts shared across forecasting, optimization, API, and tests.

All money amounts are stored as exact integer minor units (`*_minor`, e.g., paise for INR).
Quantities use Decimal (serialized safely) and explicit unit strings.
Timestamps are UTC; business dates are calendar dates in the workspace timezone.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Role(StrEnum):
    OWNER = "owner"
    PLANNER = "planner"
    APPROVER = "approver"
    VIEWER = "viewer"


class CalendarType(StrEnum):
    CALENDAR_DAYS = "calendar_days"
    WORKING_DAYS = "working_days"


class DemandSegment(StrEnum):
    STEADY = "steady"
    SEASONAL = "seasonal"
    INTERMITTENT = "intermittent"
    COLD_START = "cold_start"
    DISCONTINUED = "discontinued"


class ConfidenceLevel(StrEnum):
    STANDARD = "standard"
    LOW = "low"
    INSUFFICIENT = "insufficient"
    MANUAL = "manual"


class RecommendationStatus(StrEnum):
    OK = "ok"
    EXPEDITE_OR_TRANSFER = "expedite_or_transfer"
    DEFERRED = "deferred"
    BLOCKED_MISSING_COST = "blocked_missing_cost"
    ZERO_NEED = "zero_need"
    INFEASIBLE = "infeasible"


class PlanStatus(StrEnum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    STALE = "stale"


# ---------------------------------------------------------------------------
# Forecasting Engine Contracts
# ---------------------------------------------------------------------------


class SalesObservation(BaseModel):
    model_config = ConfigDict(frozen=True)

    business_date: date
    quantity: Decimal
    unit: str = "unit"
    status: str = "sold"  # sold | cancelled | returned
    is_promo: bool = False
    stockout_censored: bool = False


class ForecastSkuInput(BaseModel):
    sku: str
    location_code: str
    category: str = "General"
    base_unit: str = "unit"
    status: str = "active"  # active | discontinued
    observations: list[SalesObservation]
    manual_daily_forecast: Decimal | None = None
    promo_uplift_pct: Decimal = Decimal("0")
    future_promo_dates: list[date] = Field(default_factory=list)


class ForecastPoint(BaseModel):
    target_date: date
    p10: Decimal | None = None
    p50: Decimal
    p90: Decimal | None = None


class BacktestSummary(BaseModel):
    model_name: str
    baseline_name: str
    horizon_days: int
    demand_segment: DemandSegment
    mae: float
    wape: float | None  # None when sum(|actual|) == 0
    signed_bias: float  # mean(forecast - actual); positive = overforecasting
    interval_coverage: float | None
    sample_size: int
    is_winner: bool
    sim_fill_rate: float | None = None
    sim_stockout_days: int | None = None
    sim_avg_inventory_minor: int | None = None
    sim_cash_required_minor: int | None = None


class ForecastExplanation(BaseModel):
    sku: str
    location_code: str
    cutoff_date: date
    selected_model: str
    model_version: str
    demand_segment: DemandSegment
    confidence_level: ConfidenceLevel
    history_days: int
    non_zero_days: int
    closed_days_excluded: int
    stockout_days_flagged: int
    returns_excluded_units: Decimal
    outlier_dates: list[date] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    backtest_comparison: list[BacktestSummary] = Field(default_factory=list)


class SkuForecastResult(BaseModel):
    sku: str
    location_code: str
    cutoff_date: date
    horizon_days: int
    selected_model: str
    model_version: str
    demand_segment: DemandSegment
    confidence_level: ConfidenceLevel
    points: list[ForecastPoint]
    protection_period_p50: Decimal
    protection_period_quantile: Decimal | None = None
    explanation: ForecastExplanation
    backtest_metrics: list[BacktestSummary] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Replenishment & Optimization Contracts
# ---------------------------------------------------------------------------


class InboundLine(BaseModel):
    po_number: str
    po_line_ref: str
    ordered_qty: Decimal
    received_qty: Decimal = Decimal("0")
    cancelled_qty: Decimal = Decimal("0")
    already_in_stock_qty: Decimal = Decimal("0")
    expected_arrival_date: date
    confirmed: bool = True
    unit: str = "unit"
    unit_conversion_factor: Decimal = Decimal("1")


class ReplenishmentSkuInput(BaseModel):
    sku: str
    product_name: str
    location_code: str
    supplier_code: str | None
    supplier_name: str | None
    currency: str = "INR"
    base_unit: str = "unit"
    purchase_unit: str = "unit"
    unit_conversion_factor: Decimal = Decimal("1")
    as_of_date: date
    physical_on_hand: Decimal
    reserved_units: Decimal = Decimal("0")
    unavailable_units: Decimal = Decimal("0")
    unreserved_backorders: Decimal = Decimal("0")
    net_already_subtracted: bool = False
    lead_time_days: int = 7
    review_interval_days: int = 7
    calendar_type: CalendarType = CalendarType.CALENDAR_DAYS
    explicit_safety_stock: Decimal | None = None
    service_target: float = 0.95
    moq_units: Decimal = Decimal("1")  # in purchase_unit
    pack_size_units: Decimal = Decimal("1")  # in purchase_unit
    unit_cost_minor: int | None = None  # per purchase_unit in minor units
    landed_charge_per_unit_minor: int = 0
    unit_margin_minor: int | None = None
    priority_weight: float = 1.0
    shelf_life_days: int | None = None
    daily_demand_forecast: list[Decimal]  # length >= horizon H
    protection_period_quantile_demand: Decimal | None = None
    inbound_lines: list[InboundLine] = Field(default_factory=list)


class DailyProjectionPoint(BaseModel):
    day_index: int  # 0 = snapshot, 1..H = projection days
    calendar_date: date
    opening_stock: Decimal
    receipts_arriving: Decimal
    demand: Decimal
    closing_stock: Decimal
    unmet_demand: Decimal


class ReplenishmentLineResult(BaseModel):
    sku: str
    product_name: str
    location_code: str
    supplier_code: str | None
    supplier_name: str | None
    currency: str
    as_of_date: date
    horizon_days: int
    available_stock: Decimal
    eligible_inbound: Decimal
    later_inbound: Decimal
    expected_demand_h: Decimal
    safety_stock_used: Decimal
    target_stock: Decimal
    raw_need_base: Decimal
    raw_need_purchase: Decimal
    unconstrained_order_qty: Decimal
    recommended_order_qty: Decimal
    packs_ordered: int
    pack_size_units: Decimal
    moq_units: Decimal
    unit_cost_minor: int | None
    line_cost_minor: int
    stock_cover_days: float | None
    expedite_or_transfer: bool
    earliest_shortfall_date: date | None
    first_unmet_day: int | None
    uncovered_units: Decimal
    latest_feasible_order_date: date | None
    priority_score: float
    status_flag: RecommendationStatus
    daily_ledger: list[DailyProjectionPoint] = Field(default_factory=list)
    explanation: dict[str, Any] = Field(default_factory=dict)


class SupplierPolicyInput(BaseModel):
    supplier_code: str
    supplier_name: str
    currency: str = "INR"
    min_order_value_minor: int = 0
    landed_charge_minor: int = 0
    calendar_type: CalendarType = CalendarType.CALENDAR_DAYS
    lead_time_days: int = 7


class ConstrainedPlanInput(BaseModel):
    currency: str = "INR"
    budget_minor: int | None = None
    items: list[ReplenishmentSkuInput]
    suppliers: list[SupplierPolicyInput] = Field(default_factory=list)
    solver_timeout_ms: int = 2000


class ConstrainedPlanResult(BaseModel):
    currency: str
    budget_minor: int | None
    total_unconstrained_cost_minor: int
    total_funded_cost_minor: int
    remaining_budget_minor: int | None
    solver_used: str  # "highs_milp" | "deterministic_greedy_fallback" | "unconstrained"
    is_feasible: bool
    infeasibility_reason: str | None = None
    lines: list[ReplenishmentLineResult]
    deferred_summary: list[dict[str, Any]] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Sample Store Contract
# ---------------------------------------------------------------------------


class SampleScenarioRequest(BaseModel):
    budget_inr: float = 250000.0
    supplier_delay_days: int = 0
    delayed_supplier_code: str | None = None
    service_target: float = 0.95
    promo_uplift_pct: float = 0.0
    warehouse_code: str | None = None
    as_of_date: date | None = None
    timestamp_utc: datetime | None = None
