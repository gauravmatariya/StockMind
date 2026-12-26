"""Deterministic seeded Indian FMCG/beverage distributor sample store (zero DB access)."""

from __future__ import annotations

import copy
import hashlib
import math
import random
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from typing import Any

from app.contracts import (
    BacktestSummary,
    CalendarType,
    ConstrainedPlanInput,
    ConstrainedPlanResult,
    DemandSegment,
    ForecastSkuInput,
    InboundLine,
    RecommendationStatus,
    ReplenishmentLineResult,
    ReplenishmentSkuInput,
    SalesObservation,
    SampleScenarioRequest,
    SkuForecastResult,
    SupplierPolicyInput,
)
from app.domain.calendar import (
    MON_TO_SAT_MASK,
    build_projection_dates,
    is_working_day,
    to_kolkata_date,
)
from app.forecasting.engine import forecast_sku
from app.optimization.planner import optimize_purchase_plan

DEFAULT_SAMPLE_SEED = 20261221
DEFAULT_SAMPLE_AS_OF_DATE = date(2026, 12, 21)
_ZERO = Decimal("0")


def _norm_ppf(p: float) -> float:
    """Rational inverse standard normal CDF (Acklam approximation) for service-level scaling."""
    p = min(0.999, max(0.50, p))
    if p == 0.5:
        return 0.0
    a = (
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    )
    b = (
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    )
    c = (
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    )
    d = (
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e00,
        3.754408661907416e00,
    )
    p_high = 1.0 - 0.02425
    if p <= p_high:
        q = p - 0.5
        r = q * q
        return (
            (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q
            / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
        )
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    return -(
        (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5])
        / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    )


@dataclass(frozen=True)
class _SkuBlueprint:
    sku: str
    product_name: str
    category: str
    location_code: str
    supplier_code: str
    base_unit: str
    purchase_unit: str
    unit_conversion_factor: Decimal
    unit_cost_minor: int | None
    unit_margin_minor: int | None
    moq_units: Decimal
    pack_size_units: Decimal
    # steady | seasonal_diwali | seasonal_monsoon | seasonal_summer
    # | intermittent | cold_start | discontinued
    archetype: str
    base_daily: float
    physical_days_cover: float
    reserved_units: Decimal = _ZERO
    unavailable_units: Decimal = _ZERO
    unreserved_backorders: Decimal = _ZERO
    shelf_life_days: int | None = None
    priority_weight: float = 1.0
    has_stockout_censoring: bool = False
    has_returns: bool = False
    has_promo: bool = False
    is_stale_snapshot: bool = False
    inbound_spec: str = "none"  # none|within_h|later|partial_cancel|unconfirmed_late


@dataclass(frozen=True)
class SampleSkuRecord:
    sku: str
    product_name: str
    category: str
    location_code: str
    supplier_code: str
    supplier_name: str
    base_unit: str
    purchase_unit: str
    as_of_at: datetime
    is_stale: bool
    forecast_input: ForecastSkuInput
    forecast_result: SkuForecastResult
    replenishment_input: ReplenishmentSkuInput
    baseline_replenishment: ReplenishmentLineResult


@dataclass(frozen=True)
class SampleStoreDataset:
    seed: int
    as_of_date: date
    currency: str
    locations: list[dict[str, str]]
    suppliers: list[SupplierPolicyInput]
    supplier_metadata: list[dict[str, Any]]
    records: list[SampleSkuRecord]
    data_version: str


_SUPPLIER_POLICIES = [
    SupplierPolicyInput(
        supplier_code="SUP-NILGIRI",
        supplier_name="Nilgiri Tea Co.",
        currency="INR",
        min_order_value_minor=1500000,  # ₹15,000
        landed_charge_minor=150000,  # ₹1,500
        calendar_type=CalendarType.CALENDAR_DAYS,
        lead_time_days=7,
    ),
    SupplierPolicyInput(
        supplier_code="SUP-DECCAN",
        supplier_name="Deccan Staples & Oils",
        currency="INR",
        min_order_value_minor=2000000,  # ₹20,000
        landed_charge_minor=200000,  # ₹2,000
        calendar_type=CalendarType.WORKING_DAYS,
        lead_time_days=5,
    ),
    SupplierPolicyInput(
        supplier_code="SUP-SHAKTI",
        supplier_name="Shakti FMCG Supplies",
        currency="INR",
        min_order_value_minor=1000000,  # ₹10,000
        landed_charge_minor=100000,  # ₹1,000
        calendar_type=CalendarType.CALENDAR_DAYS,
        lead_time_days=6,
    ),
]

_SUPPLIER_LOOKUP = {s.supplier_code: s for s in _SUPPLIER_POLICIES}

_BLUEPRINTS: list[_SkuBlueprint] = [
    # 1..12: Steady core movers across BLR-WH1 and BOM-WH2
    _SkuBlueprint(
        sku="KM-TEA-250",
        product_name="Assam Gold CTC Tea 250g",
        category="Beverages",
        location_code="BLR-WH1",
        supplier_code="SUP-NILGIRI",
        base_unit="pack",
        purchase_unit="case",
        unit_conversion_factor=Decimal("12"),
        unit_cost_minor=150000,  # ₹1,500/case (₹125/pack)
        unit_margin_minor=45000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="steady",
        base_daily=18.5,
        physical_days_cover=2.3,
        reserved_units=Decimal("12"),
        unavailable_units=Decimal("6"),
        priority_weight=1.6,
        has_stockout_censoring=True,
        has_returns=True,
        has_promo=True,
        inbound_spec="later",
    ),
    _SkuBlueprint(
        sku="KM-TEA-500",
        product_name="Nilgiri Dust Tea 500g",
        category="Beverages",
        location_code="BOM-WH2",
        supplier_code="SUP-NILGIRI",
        base_unit="pack",
        purchase_unit="case",
        unit_conversion_factor=Decimal("10"),
        unit_cost_minor=240000,
        unit_margin_minor=60000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="steady",
        base_daily=14.0,
        physical_days_cover=5.0,
        reserved_units=Decimal("8"),
        inbound_spec="within_h",
    ),
    _SkuBlueprint(
        sku="KM-COF-200",
        product_name="Coorg Filter Coffee 200g",
        category="Beverages",
        location_code="BLR-WH1",
        supplier_code="SUP-NILGIRI",
        base_unit="pack",
        purchase_unit="case",
        unit_conversion_factor=Decimal("12"),
        unit_cost_minor=216000,
        unit_margin_minor=58000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="steady",
        base_daily=12.0,
        physical_days_cover=3.5,
        has_returns=True,
        inbound_spec="partial_cancel",
    ),
    _SkuBlueprint(
        sku="DC-RICE-5KG",
        product_name="Sona Masoori Rice 5kg",
        category="Staples",
        location_code="BLR-WH1",
        supplier_code="SUP-DECCAN",
        base_unit="bag",
        purchase_unit="bag",
        unit_conversion_factor=Decimal("1"),
        unit_cost_minor=34000,
        unit_margin_minor=7500,
        moq_units=Decimal("20"),
        pack_size_units=Decimal("5"),
        archetype="steady",
        base_daily=22.0,
        physical_days_cover=6.5,
        reserved_units=Decimal("15"),
        priority_weight=1.4,
        has_promo=True,
    ),
    _SkuBlueprint(
        sku="DC-ATTA-10KG",
        product_name="Chakki Fresh Wheat Atta 10kg",
        category="Staples",
        location_code="BOM-WH2",
        supplier_code="SUP-DECCAN",
        base_unit="bag",
        purchase_unit="bag",
        unit_conversion_factor=Decimal("1"),
        unit_cost_minor=42000,
        unit_margin_minor=9000,
        moq_units=Decimal("15"),
        pack_size_units=Decimal("5"),
        archetype="steady",
        base_daily=20.0,
        physical_days_cover=4.0,
        unavailable_units=Decimal("5"),
        priority_weight=1.5,
        inbound_spec="within_h",
    ),
    _SkuBlueprint(
        sku="DC-OIL-1L",
        product_name="Refined Sunflower Oil 1L",
        category="Oils & Ghee",
        location_code="BLR-WH1",
        supplier_code="SUP-DECCAN",
        base_unit="bottle",
        purchase_unit="carton",
        unit_conversion_factor=Decimal("12"),
        unit_cost_minor=168000,
        unit_margin_minor=32000,
        moq_units=Decimal("3"),
        pack_size_units=Decimal("1"),
        archetype="steady",
        base_daily=28.0,
        physical_days_cover=2.8,
        priority_weight=1.7,
        has_stockout_censoring=True,
        inbound_spec="unconfirmed_late",
    ),
    _SkuBlueprint(
        sku="DC-DAL-1KG",
        product_name="Unpolished Toor Dal 1kg",
        category="Staples",
        location_code="BOM-WH2",
        supplier_code="SUP-DECCAN",
        base_unit="pack",
        purchase_unit="sack",
        unit_conversion_factor=Decimal("25"),
        unit_cost_minor=350000,
        unit_margin_minor=75000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="steady",
        base_daily=15.0,
        physical_days_cover=16.0,
    ),
    _SkuBlueprint(
        sku="SH-SOAP-4PK",
        product_name="Sandalwood Bath Soap 4x100g",
        category="Personal Care",
        location_code="BLR-WH1",
        supplier_code="SUP-SHAKTI",
        base_unit="pack",
        purchase_unit="case",
        unit_conversion_factor=Decimal("24"),
        unit_cost_minor=264000,
        unit_margin_minor=72000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="steady",
        base_daily=16.0,
        physical_days_cover=8.0,
        has_returns=True,
    ),
    _SkuBlueprint(
        sku="SH-DET-1KG",
        product_name="Matic Detergent Powder 1kg",
        category="Home Care",
        location_code="BOM-WH2",
        supplier_code="SUP-SHAKTI",
        base_unit="pack",
        purchase_unit="case",
        unit_conversion_factor=Decimal("12"),
        unit_cost_minor=192000,
        unit_margin_minor=48000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="steady",
        base_daily=11.0,
        physical_days_cover=19.0,
    ),
    _SkuBlueprint(
        sku="SH-BISC-12PK",
        product_name="Butter Marie Biscuit Family Pack",
        category="Snacks",
        location_code="BLR-WH1",
        supplier_code="SUP-SHAKTI",
        base_unit="pack",
        purchase_unit="carton",
        unit_conversion_factor=Decimal("20"),
        unit_cost_minor=120000,
        unit_margin_minor=34000,
        moq_units=Decimal("3"),
        pack_size_units=Decimal("1"),
        archetype="steady",
        base_daily=24.0,
        physical_days_cover=5.5,
        has_promo=True,
    ),
    _SkuBlueprint(
        sku="DC-SUGAR-1KG",
        product_name="Sulphur-Free Cane Sugar 1kg",
        category="Staples",
        location_code="BLR-WH1",
        supplier_code="SUP-DECCAN",
        base_unit="pack",
        purchase_unit="sack",
        unit_conversion_factor=Decimal("30"),
        unit_cost_minor=156000,
        unit_margin_minor=30000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="steady",
        base_daily=19.0,
        physical_days_cover=11.0,
    ),
    _SkuBlueprint(
        sku="SH-PASTE-150",
        product_name="Herbal Toothpaste 150g",
        category="Personal Care",
        location_code="BOM-WH2",
        supplier_code="SUP-SHAKTI",
        base_unit="unit",
        purchase_unit="box",
        unit_conversion_factor=Decimal("24"),
        unit_cost_minor=216000,
        unit_margin_minor=62000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="steady",
        base_daily=10.5,
        physical_days_cover=9.0,
        is_stale_snapshot=True,
    ),
    # 13..20: Seasonal SKUs (Diwali, Monsoon, Summer)
    _SkuBlueprint(
        sku="DC-GHEE-1L",
        product_name="A2 Cow Bilona Ghee 1L Jar",
        category="Oils & Ghee",
        location_code="BLR-WH1",
        supplier_code="SUP-DECCAN",
        base_unit="jar",
        purchase_unit="case",
        unit_conversion_factor=Decimal("6"),
        unit_cost_minor=450000,
        unit_margin_minor=105000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="seasonal_diwali",
        base_daily=8.0,
        physical_days_cover=4.5,
        priority_weight=1.35,
        has_promo=True,
    ),
    _SkuBlueprint(
        sku="DC-DRYFRT-500",
        product_name="Festive Dry Fruit Assortment 500g",
        category="Festive & Gifting",
        location_code="BOM-WH2",
        supplier_code="SUP-DECCAN",
        base_unit="box",
        purchase_unit="case",
        unit_conversion_factor=Decimal("10"),
        unit_cost_minor=520000,
        unit_margin_minor=150000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="seasonal_diwali",
        base_daily=6.0,
        physical_days_cover=14.0,
        has_returns=True,
    ),
    _SkuBlueprint(
        sku="KM-SPICE-CHAI",
        product_name="Monsoon Masala Chai Premix 250g",
        category="Beverages",
        location_code="BOM-WH2",
        supplier_code="SUP-NILGIRI",
        base_unit="pack",
        purchase_unit="case",
        unit_conversion_factor=Decimal("12"),
        unit_cost_minor=192000,
        unit_margin_minor=54000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="seasonal_monsoon",
        base_daily=9.0,
        physical_days_cover=6.0,
        has_stockout_censoring=True,
    ),
    _SkuBlueprint(
        sku="SH-PAKORA-500",
        product_name="Crispy Besan Pakora Mix 500g",
        category="Snacks",
        location_code="BLR-WH1",
        supplier_code="SUP-SHAKTI",
        base_unit="pack",
        purchase_unit="carton",
        unit_conversion_factor=Decimal("16"),
        unit_cost_minor=144000,
        unit_margin_minor=42000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="seasonal_monsoon",
        base_daily=11.0,
        physical_days_cover=7.5,
    ),
    _SkuBlueprint(
        sku="SH-UMB-FOLD",
        product_name="Windproof Compact Umbrella",
        category="Seasonal Utility",
        location_code="BOM-WH2",
        supplier_code="SUP-SHAKTI",
        base_unit="unit",
        purchase_unit="carton",
        unit_conversion_factor=Decimal("12"),
        unit_cost_minor=336000,
        unit_margin_minor=96000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="seasonal_monsoon",
        base_daily=4.5,
        physical_days_cover=25.0,
    ),
    _SkuBlueprint(
        sku="KM-ICETEA-400",
        product_name="Lemon Ice Tea Instant 400g",
        category="Beverages",
        location_code="BLR-WH1",
        supplier_code="SUP-NILGIRI",
        base_unit="jar",
        purchase_unit="case",
        unit_conversion_factor=Decimal("12"),
        unit_cost_minor=228000,
        unit_margin_minor=64000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="seasonal_summer",
        base_daily=7.5,
        physical_days_cover=10.0,
    ),
    _SkuBlueprint(
        sku="SH-MANGO-1L",
        product_name="Alphonso Mango Nectar 1L",
        category="Beverages",
        location_code="BOM-WH2",
        supplier_code="SUP-SHAKTI",
        base_unit="pack",
        purchase_unit="case",
        unit_conversion_factor=Decimal("12"),
        unit_cost_minor=132000,
        unit_margin_minor=36000,
        moq_units=Decimal("3"),
        pack_size_units=Decimal("1"),
        archetype="seasonal_summer",
        base_daily=12.0,
        physical_days_cover=8.0,
    ),
    _SkuBlueprint(
        sku="KM-DECOCT-500",
        product_name="Fresh Craft Coffee Decoction 500ml",
        category="Beverages",
        location_code="BLR-WH1",
        supplier_code="SUP-NILGIRI",
        base_unit="bottle",
        purchase_unit="crate",
        unit_conversion_factor=Decimal("6"),
        unit_cost_minor=150000,
        unit_margin_minor=45000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="seasonal_summer",
        base_daily=9.5,
        physical_days_cover=2.0,
        shelf_life_days=10,  # Perishable chilled SKU
        priority_weight=1.3,
    ),
    # 21..24: Intermittent / lumpy B2B items
    _SkuBlueprint(
        sku="KM-URN-10L",
        product_name="Commercial Tea Urn Valve Kit",
        category="Equipment Spares",
        location_code="BLR-WH1",
        supplier_code="SUP-NILGIRI",
        base_unit="unit",
        purchase_unit="box",
        unit_conversion_factor=Decimal("5"),
        unit_cost_minor=275000,
        unit_margin_minor=85000,
        moq_units=Decimal("1"),
        pack_size_units=Decimal("1"),
        archetype="intermittent",
        base_daily=1.2,
        physical_days_cover=4.0,
    ),
    _SkuBlueprint(
        sku="DC-DRUM-25KG",
        product_name="HORECA Bulk Garam Masala 25kg",
        category="Spices",
        location_code="BOM-WH2",
        supplier_code="SUP-DECCAN",
        base_unit="drum",
        purchase_unit="drum",
        unit_conversion_factor=Decimal("1"),
        unit_cost_minor=480000,
        unit_margin_minor=120000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="intermittent",
        base_daily=0.8,
        physical_days_cover=5.0,
    ),
    _SkuBlueprint(
        sku="SH-FILT-RO",
        product_name="Industrial Water Filter Cartridge",
        category="Equipment Spares",
        location_code="BLR-WH1",
        supplier_code="SUP-SHAKTI",
        base_unit="unit",
        purchase_unit="box",
        unit_conversion_factor=Decimal("4"),
        unit_cost_minor=320000,
        unit_margin_minor=95000,
        moq_units=Decimal("1"),
        pack_size_units=Decimal("1"),
        archetype="intermittent",
        base_daily=1.0,
        physical_days_cover=15.0,
    ),
    _SkuBlueprint(
        sku="KM-TIN-5KG",
        product_name="Estate Orthodox Leaf Tin 5kg",
        category="Beverages",
        location_code="BOM-WH2",
        supplier_code="SUP-NILGIRI",
        base_unit="tin",
        purchase_unit="tin",
        unit_conversion_factor=Decimal("1"),
        unit_cost_minor=390000,
        unit_margin_minor=110000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="intermittent",
        base_daily=0.9,
        physical_days_cover=3.0,
    ),
    # 25..26: New / Cold-start SKUs (< 5 days history)
    _SkuBlueprint(
        sku="KM-MATCHA-100",
        product_name="Ceremonial Matcha Blend 100g",
        category="Beverages",
        location_code="BLR-WH1",
        supplier_code="SUP-NILGIRI",
        base_unit="tin",
        purchase_unit="case",
        unit_conversion_factor=Decimal("6"),
        unit_cost_minor=360000,
        unit_margin_minor=120000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="cold_start",
        base_daily=6.0,
        physical_days_cover=3.0,
    ),
    _SkuBlueprint(
        sku="SH-MILLET-500",
        product_name="Ragi Millet Crunch Mix 500g",
        category="Snacks",
        location_code="BOM-WH2",
        supplier_code="SUP-SHAKTI",
        base_unit="pack",
        purchase_unit="carton",
        unit_conversion_factor=Decimal("12"),
        unit_cost_minor=156000,
        unit_margin_minor=45000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="cold_start",
        base_daily=8.0,
        physical_days_cover=12.0,
    ),
    # 27: Discontinued SKU
    _SkuBlueprint(
        sku="SH-SODA-OLD",
        product_name="Classic Ginger Fizz 300ml (Legacy)",
        category="Beverages",
        location_code="BLR-WH1",
        supplier_code="SUP-SHAKTI",
        base_unit="bottle",
        purchase_unit="case",
        unit_conversion_factor=Decimal("24"),
        unit_cost_minor=96000,
        unit_margin_minor=24000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="discontinued",
        base_daily=5.0,
        physical_days_cover=10.0,
    ),
    # 28..29: Missing unit cost SKUs (blocked_missing_cost)
    _SkuBlueprint(
        sku="DC-QUINOA-1KG",
        product_name="Organic White Quinoa 1kg",
        category="Staples",
        location_code="BLR-WH1",
        supplier_code="SUP-DECCAN",
        base_unit="pack",
        purchase_unit="case",
        unit_conversion_factor=Decimal("10"),
        unit_cost_minor=None,  # Missing cost -> blocked_missing_cost
        unit_margin_minor=None,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="steady",
        base_daily=7.0,
        physical_days_cover=4.0,
    ),
    _SkuBlueprint(
        sku="KM-OOLONG-100",
        product_name="Darjeeling First Flush Oolong 100g",
        category="Beverages",
        location_code="BOM-WH2",
        supplier_code="SUP-NILGIRI",
        base_unit="tin",
        purchase_unit="case",
        unit_conversion_factor=Decimal("8"),
        unit_cost_minor=None,  # Missing cost -> blocked_missing_cost
        unit_margin_minor=None,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="steady",
        base_daily=5.0,
        physical_days_cover=3.5,
    ),
    # 30: Excess / zero-need SKU
    _SkuBlueprint(
        sku="DC-SALT-1KG",
        product_name="Iodized Crystal Salt 1kg",
        category="Staples",
        location_code="BOM-WH2",
        supplier_code="SUP-DECCAN",
        base_unit="pack",
        purchase_unit="sack",
        unit_conversion_factor=Decimal("25"),
        unit_cost_minor=60000,
        unit_margin_minor=15000,
        moq_units=Decimal("2"),
        pack_size_units=Decimal("1"),
        archetype="steady",
        base_daily=12.0,
        physical_days_cover=30.0,
    ),
]


def _seasonal_multiplier(archetype: str, d: date) -> float:
    m = d.month
    wd = d.weekday()
    # Mild Mon-Sat B2B weekday pattern (Fri/Sat restock heavier)
    wd_factor = (1.05, 1.0, 0.96, 1.0, 1.12, 1.16, 0.0)[wd]
    if archetype == "seasonal_diwali":
        season = 1.95 if m in (10, 11) else (1.25 if m == 12 else 0.72)
        return season * wd_factor
    if archetype == "seasonal_monsoon":
        season = 1.85 if m in (7, 8, 9) else (1.10 if m == 6 else 0.75)
        return season * wd_factor
    if archetype == "seasonal_summer":
        season = 1.80 if m in (4, 5, 6) else (1.10 if m == 3 else 0.78)
        return season * wd_factor
    return wd_factor


def _build_observations_for_sku(
    bp: _SkuBlueprint,
    as_of_date: date,
    rng: random.Random,
) -> list[SalesObservation]:
    obs: list[SalesObservation] = []
    if bp.archetype == "cold_start":
        span = 3 if bp.sku.endswith("100") else 4
    else:
        span = 375

    start_date = as_of_date - timedelta(days=span - 1)
    for offset in range(span):
        d = start_date + timedelta(days=offset)
        if not is_working_day(d, working_days_mask=MON_TO_SAT_MASK, use_india_holidays=True):
            continue

        if bp.archetype == "discontinued":
            scale = 0.3 if offset > span - 45 else 1.0
            qty = round(max(0.0, bp.base_daily * scale + rng.gauss(0, 1.0)))
            obs.append(
                SalesObservation(business_date=d, quantity=Decimal(str(qty)), unit=bp.base_unit)
            )
            continue

        if bp.archetype == "intermittent":
            if rng.random() < 0.24:
                qty = max(1, int(round(bp.base_daily * rng.uniform(2.5, 5.5))))
            else:
                qty = 0
            obs.append(
                SalesObservation(business_date=d, quantity=Decimal(str(qty)), unit=bp.base_unit)
            )
            continue

        mult = _seasonal_multiplier(bp.archetype, d)
        is_promo = bp.has_promo and d.day in (1, 15)
        if is_promo:
            mult *= 1.35

        mean_qty = bp.base_daily * mult
        raw_qty = max(0, int(round(rng.gauss(mean_qty, max(0.8, 0.14 * mean_qty)))))
        stockout_censored = False
        if bp.has_stockout_censoring and offset in (span - 48, span - 47, span - 18, span - 17):
            raw_qty = max(0, int(raw_qty * 0.2))
            stockout_censored = True

        obs.append(
            SalesObservation(
                business_date=d,
                quantity=Decimal(str(raw_qty)),
                unit=bp.base_unit,
                status="sold",
                is_promo=is_promo,
                stockout_censored=stockout_censored,
            )
        )

        if bp.has_returns and raw_qty > 2 and offset % 29 == 0:
            obs.append(
                SalesObservation(
                    business_date=d,
                    quantity=Decimal("1"),
                    unit=bp.base_unit,
                    status="returned",
                )
            )
        if offset % 61 == 0 and raw_qty > 0:
            obs.append(
                SalesObservation(
                    business_date=d,
                    quantity=Decimal("1"),
                    unit=bp.base_unit,
                    status="cancelled",
                )
            )

    return obs


def _build_inbound_lines(bp: _SkuBlueprint, as_of_date: date) -> list[InboundLine]:
    conv = bp.unit_conversion_factor
    if bp.inbound_spec == "within_h":
        return [
            InboundLine(
                po_number=f"PO-2026-{bp.sku[:4]}",
                po_line_ref="1",
                ordered_qty=Decimal("4") * conv,
                received_qty=_ZERO,
                cancelled_qty=_ZERO,
                already_in_stock_qty=_ZERO,
                expected_arrival_date=as_of_date + timedelta(days=3),
                confirmed=True,
                unit=bp.base_unit,
            )
        ]
    if bp.inbound_spec == "later":
        return [
            InboundLine(
                po_number=f"PO-2026-{bp.sku[:4]}",
                po_line_ref="1",
                ordered_qty=Decimal("40"),
                received_qty=_ZERO,
                cancelled_qty=_ZERO,
                already_in_stock_qty=_ZERO,
                expected_arrival_date=as_of_date + timedelta(days=18),
                confirmed=True,
                unit=bp.base_unit,
            )
        ]
    if bp.inbound_spec == "partial_cancel":
        return [
            InboundLine(
                po_number=f"PO-2026-{bp.sku[:4]}",
                po_line_ref="1",
                ordered_qty=Decimal("60"),
                received_qty=Decimal("20"),
                cancelled_qty=Decimal("10"),
                already_in_stock_qty=_ZERO,
                expected_arrival_date=as_of_date + timedelta(days=4),
                confirmed=True,
                unit=bp.base_unit,
            )
        ]
    if bp.inbound_spec == "unconfirmed_late":
        return [
            InboundLine(
                po_number=f"PO-2026-{bp.sku[:4]}",
                po_line_ref="1",
                ordered_qty=Decimal("36"),
                received_qty=_ZERO,
                cancelled_qty=_ZERO,
                already_in_stock_qty=_ZERO,
                expected_arrival_date=as_of_date - timedelta(days=2),
                confirmed=False,
                unit=bp.base_unit,
            )
        ]
    return []


@lru_cache(maxsize=8)
def generate_sample_store(
    seed: int = DEFAULT_SAMPLE_SEED,
    as_of_date: date = DEFAULT_SAMPLE_AS_OF_DATE,
) -> SampleStoreDataset:
    """Build the deterministic 30-SKU Indian distributor sample store dataset."""
    rng = random.Random(seed)
    records: list[SampleSkuRecord] = []
    hasher = hashlib.sha256()
    hasher.update(f"{seed}:{as_of_date.isoformat()}".encode())

    staging: list[
        tuple[
            _SkuBlueprint,
            SupplierPolicyInput,
            ForecastSkuInput,
            SkuForecastResult,
            ReplenishmentSkuInput,
            datetime,
        ]
    ] = []

    for bp in _BLUEPRINTS:
        sup = _SUPPLIER_LOOKUP[bp.supplier_code]
        obs = _build_observations_for_sku(bp, as_of_date, rng)
        future_promos = (
            [as_of_date + timedelta(days=5), as_of_date + timedelta(days=6)]
            if bp.has_promo
            else []
        )
        f_input = ForecastSkuInput(
            sku=bp.sku,
            location_code=bp.location_code,
            category=bp.category,
            base_unit=bp.base_unit,
            status="discontinued" if bp.archetype == "discontinued" else "active",
            observations=obs,
            promo_uplift_pct=Decimal("10") if bp.has_promo else _ZERO,
            future_promo_dates=future_promos,
        )
        horizon_h = sup.lead_time_days + 7
        f_res = forecast_sku(
            f_input,
            cutoff_date=as_of_date,
            horizon_days=30,
            granularity="daily",
            working_days_mask=MON_TO_SAT_MASK,
            use_india_holidays=True,
            random_seed=seed,
        )

        # Align daily forecast vector strictly to projection_dates in supplier's calendar_type.
        proj_dates = build_projection_dates(
            as_of_date=as_of_date,
            horizon_days=horizon_h,
            calendar_type=sup.calendar_type,
            working_days_mask=MON_TO_SAT_MASK,
            use_india_holidays=True,
        )
        p50_by_date = {pt.target_date: pt.p50 for pt in f_res.points}
        open_p50s = [pt.p50 for pt in f_res.points if pt.p50 > _ZERO]
        fallback_p50 = open_p50s[-1] if open_p50s else _ZERO
        daily_vec = [p50_by_date.get(d, fallback_p50) for d in proj_dates]
        prot_quantile: Decimal | None = None
        if f_res.protection_period_quantile is not None and f_res.protection_period_p50 > _ZERO:
            ratio = f_res.protection_period_quantile / f_res.protection_period_p50
            h_sum = sum(daily_vec, _ZERO)
            prot_quantile = (h_sum * ratio).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        available_target = Decimal(str(round(bp.base_daily * bp.physical_days_cover)))
        physical_on_hand = available_target + bp.reserved_units + bp.unavailable_units
        inbound = _build_inbound_lines(bp, as_of_date)

        r_input = ReplenishmentSkuInput(
            sku=bp.sku,
            product_name=bp.product_name,
            location_code=bp.location_code,
            supplier_code=bp.supplier_code,
            supplier_name=sup.supplier_name,
            currency="INR",
            base_unit=bp.base_unit,
            purchase_unit=bp.purchase_unit,
            unit_conversion_factor=bp.unit_conversion_factor,
            as_of_date=as_of_date,
            physical_on_hand=physical_on_hand,
            reserved_units=bp.reserved_units,
            unavailable_units=bp.unavailable_units,
            unreserved_backorders=bp.unreserved_backorders,
            lead_time_days=sup.lead_time_days,
            review_interval_days=7,
            calendar_type=sup.calendar_type,
            explicit_safety_stock=(
                Decimal("10") if bp.archetype == "cold_start" else None
            ),
            service_target=0.95,
            moq_units=bp.moq_units,
            pack_size_units=bp.pack_size_units,
            unit_cost_minor=bp.unit_cost_minor,
            unit_margin_minor=bp.unit_margin_minor,
            priority_weight=bp.priority_weight,
            shelf_life_days=bp.shelf_life_days,
            daily_demand_forecast=daily_vec,
            protection_period_quantile_demand=prot_quantile,
            inbound_lines=inbound,
        )

        snapshot_offset_hours = 72 if bp.is_stale_snapshot else 2
        as_of_at = datetime(
            as_of_date.year,
            as_of_date.month,
            as_of_date.day,
            6,
            30,
            tzinfo=UTC,
        ) - timedelta(hours=snapshot_offset_hours)
        staging.append((bp, sup, f_input, f_res, r_input, as_of_at))

    baseline_plan = optimize_purchase_plan(
        ConstrainedPlanInput(
            currency="INR",
            budget_minor=None,
            items=[row[4] for row in staging],
            suppliers=_SUPPLIER_POLICIES,
        )
    )

    for (bp, sup, f_input, f_res, r_input, as_of_at), baseline_rep in zip(
        staging, baseline_plan.lines, strict=True
    ):
        hasher.update(f"{bp.sku}:{len(f_input.observations)}:{baseline_rep.raw_need_base}".encode())
        records.append(
            SampleSkuRecord(
                sku=bp.sku,
                product_name=bp.product_name,
                category=bp.category,
                location_code=bp.location_code,
                supplier_code=bp.supplier_code,
                supplier_name=sup.supplier_name,
                base_unit=bp.base_unit,
                purchase_unit=bp.purchase_unit,
                as_of_at=as_of_at,
                is_stale=bp.is_stale_snapshot,
                forecast_input=f_input,
                forecast_result=f_res,
                replenishment_input=r_input,
                baseline_replenishment=baseline_rep,
            )
        )

    def _build_supplier_meta(sup_code: str, sup_name: str, mov: int, landed: int, cal: CalendarType, lt: int, delay: float, on_time: float) -> dict[str, Any]:
        sup_recs = [r for r in records if r.supplier_code == sup_code]
        catalog_mappings = [
            {
                "sku": r.sku,
                "product_name": r.product_name,
                "base_unit": r.base_unit,
                "purchase_unit": r.purchase_unit,
                "unit_conversion_factor": str(r.replenishment_input.unit_conversion_factor),
                "moq_units": str(r.replenishment_input.moq_units),
                "pack_size_units": str(r.replenishment_input.pack_size_units),
                "unit_cost_minor": r.replenishment_input.unit_cost_minor,
                "currency": "INR",
            }
            for r in sup_recs
        ]
        cost_history = [
            {
                "sku": r.sku,
                "product_name": r.product_name,
                "effective_date": (as_of_date - timedelta(days=90)).isoformat(),
                "unit_cost_minor": r.replenishment_input.unit_cost_minor,
                "previous_cost_minor": int(round(r.replenishment_input.unit_cost_minor * 0.94)),
                "currency": "INR",
            }
            for r in sup_recs
            if r.replenishment_input.unit_cost_minor is not None
        ][:6]
        return {
            "supplier_code": sup_code,
            "supplier_name": sup_name,
            "currency": "INR",
            "min_order_value_minor": mov,
            "landed_charge_minor": landed,
            "calendar_type": cal.value,
            "lead_time_days": lt,
            "contractual_lead_time_days": lt,
            "observed_avg_lead_time_days": round(lt + delay, 1),
            "observed_avg_delay_days": delay,
            "observed_delay_days": delay,
            "on_time_rate": on_time,
            "sku_count": len(sup_recs),
            "catalog_mappings": catalog_mappings,
            "cost_history": cost_history,
        }

    supplier_meta = [
        _build_supplier_meta("SUP-NILGIRI", "Nilgiri Tea Co.", 1500000, 150000, CalendarType.CALENDAR_DAYS, 7, 1.2, 0.86),
        _build_supplier_meta("SUP-DECCAN", "Deccan Staples & Oils", 2000000, 200000, CalendarType.WORKING_DAYS, 5, 0.8, 0.91),
        _build_supplier_meta("SUP-SHAKTI", "Shakti FMCG Supplies", 1000000, 100000, CalendarType.CALENDAR_DAYS, 6, 1.5, 0.82),
    ]

    return SampleStoreDataset(
        seed=seed,
        as_of_date=as_of_date,
        currency="INR",
        locations=[
            {"location_code": "BLR-WH1", "location_name": "Bengaluru Central"},
            {"location_code": "BOM-WH2", "location_name": "Mumbai West Hub"},
        ],
        suppliers=_SUPPLIER_POLICIES,
        supplier_metadata=supplier_meta,
        records=records,
        data_version=f"sha256:{hasher.hexdigest()[:16]}",
    )


def _apply_scenario_to_item(
    rec: SampleSkuRecord,
    req: SampleScenarioRequest,
    effective_as_of: date,
) -> ReplenishmentSkuInput:
    r_in = rec.replenishment_input.model_copy(deep=True)
    r_in.as_of_date = effective_as_of
    r_in.service_target = req.service_target

    extra_delay = max(0, req.supplier_delay_days)
    if req.delayed_supplier_code is not None and r_in.supplier_code != req.delayed_supplier_code:
        extra_delay = 0
    if extra_delay > 0:
        r_in.lead_time_days += extra_delay
        # Shift unconfirmed inbound or add delay impact cleanly.
        r_in.inbound_lines = [
            line.model_copy(
                update={
                    "expected_arrival_date": (
                        line.expected_arrival_date + timedelta(days=extra_delay)
                    )
                }
            )
            for line in r_in.inbound_lines
        ]

    horizon_h = r_in.lead_time_days + r_in.review_interval_days
    proj_dates = build_projection_dates(
        as_of_date=effective_as_of,
        horizon_days=horizon_h,
        calendar_type=r_in.calendar_type,
        working_days_mask=MON_TO_SAT_MASK,
        use_india_holidays=True,
    )
    p50_by_date = {pt.target_date: pt.p50 for pt in rec.forecast_result.points}
    by_weekday: dict[int, Decimal] = {}
    for pt in rec.forecast_result.points:
        if pt.p50 > _ZERO or r_in.calendar_type == CalendarType.CALENDAR_DAYS:
            by_weekday[pt.target_date.weekday()] = pt.p50
    fallback_val = next((v for v in by_weekday.values() if v > _ZERO), _ZERO)
    forecast_slice = [
        p50_by_date.get(d, by_weekday.get(d.weekday(), fallback_val)) for d in proj_dates
    ]

    uplift = Decimal(str(max(0.0, 1.0 + req.promo_uplift_pct / 100.0)))
    scaled_forecast = [
        (d * uplift).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) for d in forecast_slice
    ]
    r_in.daily_demand_forecast = scaled_forecast

    expected_h = sum(scaled_forecast, _ZERO)
    if (
        r_in.protection_period_quantile_demand is not None
        and rec.baseline_replenishment.expected_demand_h > _ZERO
    ):
        base_h = rec.baseline_replenishment.expected_demand_h
        base_safety = max(_ZERO, r_in.protection_period_quantile_demand - base_h)
        z_scale = _norm_ppf(req.service_target) / max(0.01, _norm_ppf(0.95))
        l_scale = math.sqrt(max(1, horizon_h) / max(1, rec.baseline_replenishment.horizon_days))
        adj_safety = (
            base_safety
            * uplift
            * Decimal(str(round(z_scale * l_scale, 4)))
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        r_in.protection_period_quantile_demand = expected_h + max(_ZERO, adj_safety)

    return r_in


@lru_cache(maxsize=64)
def _simulate_sample_scenario_cached(
    effective_as_of: date,
    budget_inr: float,
    supplier_delay_days: int,
    delayed_supplier_code: str | None,
    service_target: float,
    promo_uplift_pct: float,
    warehouse_code: str | None,
) -> ConstrainedPlanResult:
    req = SampleScenarioRequest(
        budget_inr=budget_inr,
        supplier_delay_days=supplier_delay_days,
        delayed_supplier_code=delayed_supplier_code,
        service_target=service_target,
        promo_uplift_pct=promo_uplift_pct,
        warehouse_code=warehouse_code,
        as_of_date=effective_as_of,
    )
    dataset = generate_sample_store(seed=DEFAULT_SAMPLE_SEED, as_of_date=DEFAULT_SAMPLE_AS_OF_DATE)

    selected_records = [
        rec
        for rec in dataset.records
        if warehouse_code is None or rec.location_code == warehouse_code
    ]
    scenario_items = [
        _apply_scenario_to_item(rec, req, effective_as_of) for rec in selected_records
    ]
    budget_minor = int(
        (Decimal(str(budget_inr)) * Decimal("100")).to_integral_value(rounding=ROUND_HALF_UP)
    )
    suppliers = [
        sup.model_copy(
            update={
                "lead_time_days": sup.lead_time_days
                + (
                    max(0, supplier_delay_days)
                    if delayed_supplier_code is None
                    or sup.supplier_code == delayed_supplier_code
                    else 0
                )
            }
        )
        for sup in dataset.suppliers
    ]
    return optimize_purchase_plan(
        ConstrainedPlanInput(
            currency=dataset.currency,
            budget_minor=budget_minor,
            items=scenario_items,
            suppliers=suppliers,
        )
    )


def simulate_sample_scenario(req: SampleScenarioRequest) -> ConstrainedPlanResult:
    """Run deterministic constrained replenishment simulation on the seeded sample store."""
    effective_as_of = req.as_of_date or (
        to_kolkata_date(req.timestamp_utc)
        if req.timestamp_utc is not None
        else DEFAULT_SAMPLE_AS_OF_DATE
    )
    cached = _simulate_sample_scenario_cached(
        effective_as_of,
        float(req.budget_inr),
        int(req.supplier_delay_days),
        req.delayed_supplier_code,
        float(req.service_target),
        float(req.promo_uplift_pct),
        req.warehouse_code,
    )
    return cached.model_copy(deep=True)


@lru_cache(maxsize=64)
def _get_sample_overview_cached(
    location_code: str | None,
    supplier_code: str | None,
    category: str | None,
    status: str | None,
    budget_minor: int | None,
    delay_days: int,
    delayed_supplier: str | None,
) -> dict[str, Any]:
    dataset = generate_sample_store()
    budget_inr = (budget_minor / 100.0) if budget_minor is not None else 250000.0
    plan = _simulate_sample_scenario_cached(
        DEFAULT_SAMPLE_AS_OF_DATE,
        float(budget_inr),
        int(delay_days),
        delayed_supplier,
        0.95,
        0.0,
        location_code,
    )

    rec_by_key = {(r.sku, r.location_code): r for r in dataset.records}
    filtered_lines: list[tuple[SampleSkuRecord, ReplenishmentLineResult]] = []
    for line in plan.lines:
        rec = rec_by_key[(line.sku, line.location_code)]
        if supplier_code and rec.supplier_code != supplier_code:
            continue
        if category and rec.category != category:
            continue
        if status and line.status_flag.value != status:
            continue
        filtered_lines.append((rec, line))

    stock_value_minor = 0
    skus_with_known_cost = 0
    skus_missing_cost = 0
    skus_at_risk_before_delivery = 0
    recommended_purchase_spend_minor = 0
    recommended_sku_count = 0
    stale_snapshot_count = 0
    needs_attention: list[dict[str, Any]] = []
    risk_by_sup_map: dict[str, dict[str, Any]] = {}

    for rec, line in filtered_lines:
        if rec.is_stale:
            stale_snapshot_count += 1
        if line.unit_cost_minor is None:
            skus_missing_cost += 1
        else:
            skus_with_known_cost += 1
            unit_base_cost = line.unit_cost_minor / float(
                rec.replenishment_input.unit_conversion_factor
            )
            avail_val = float(max(_ZERO, line.available_stock))
            stock_value_minor += int(round(avail_val * unit_base_cost))

        if line.expedite_or_transfer:
            skus_at_risk_before_delivery += 1
        if line.recommended_order_qty > _ZERO and line.line_cost_minor > 0:
            recommended_purchase_spend_minor += line.line_cost_minor
            recommended_sku_count += 1

        if rec.supplier_code not in risk_by_sup_map:
            risk_by_sup_map[rec.supplier_code] = {
                "supplier_code": rec.supplier_code,
                "supplier_name": rec.supplier_name,
                "at_risk_skus": 0,
                "spend_minor": 0,
            }
        if line.expedite_or_transfer:
            risk_by_sup_map[rec.supplier_code]["at_risk_skus"] += 1
        risk_by_sup_map[rec.supplier_code]["spend_minor"] += line.line_cost_minor

        if line.expedite_or_transfer or line.status_flag in (
            RecommendationStatus.BLOCKED_MISSING_COST,
            RecommendationStatus.DEFERRED,
            RecommendationStatus.INFEASIBLE,
        ):
            days_to_shortage = (
                max(0, line.first_unmet_day - 1) if line.first_unmet_day is not None else None
            )
            lead_d = rec.replenishment_input.lead_time_days
            reason = (
                f"Projected stockout day {line.first_unmet_day} "
                f"before supplier L={lead_d}d delivery"
                if line.expedite_or_transfer
                else (
                    "Missing supplier purchase cost"
                    if line.status_flag == RecommendationStatus.BLOCKED_MISSING_COST
                    else "Deferred under current budget ceiling"
                )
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
                    "reason": reason,
                }
            )

    needs_attention.sort(
        key=lambda x: (
            x["days_to_shortage"] if x["days_to_shortage"] is not None else 9999,
            -x["line_cost_minor"],
            x["sku"],
        )
    )

    return {
        "is_sample": True,
        "as_of_date": dataset.as_of_date.isoformat(),
        "last_sync_at": f"{dataset.as_of_date.isoformat()}T06:30:00Z",
        "currency": dataset.currency,
        "kpis": {
            "stock_value_minor": stock_value_minor,
            "skus_with_known_cost": skus_with_known_cost,
            "skus_missing_cost": skus_missing_cost,
            "skus_at_risk_before_delivery": skus_at_risk_before_delivery,
            "recommended_purchase_spend_minor": recommended_purchase_spend_minor,
            "recommended_sku_count": recommended_sku_count,
            "unresolved_data_issues": skus_missing_cost + stale_snapshot_count,
            "stale_snapshot_count": stale_snapshot_count,
        },
        "data_readiness": {
            "has_sales_history": True,
            "has_stock_snapshot": True,
            "has_supplier_costs": skus_missing_cost == 0,
            "has_open_pos_or_confirmed_none": True,
            "can_approve_purchase_plan": skus_missing_cost == 0,
            "blocking_reasons": (
                [f"{skus_missing_cost} SKU(s) missing unit_cost_minor"]
                if skus_missing_cost > 0
                else []
            ),
        },
        "needs_attention": needs_attention[:10],
        "risk_by_supplier": list(risk_by_sup_map.values()),
        "filter_options": {
            "locations": sorted({r.location_code for r in dataset.records}),
            "suppliers": [
                {"code": s["supplier_code"], "name": s["supplier_name"]}
                for s in dataset.supplier_metadata
            ],
            "categories": sorted({r.category for r in dataset.records}),
        },
    }


def get_sample_overview(
    *,
    location_code: str | None = None,
    supplier_code: str | None = None,
    category: str | None = None,
    status: str | None = None,
    budget_minor: int | None = None,
    delay_days: int = 0,
    delayed_supplier: str | None = None,
) -> dict[str, Any]:
    """Build `/api/v1/sample/overview` payload strictly from deterministic domain calculations."""
    return copy.deepcopy(
        _get_sample_overview_cached(
            location_code,
            supplier_code,
            category,
            status,
            budget_minor,
            int(delay_days),
            delayed_supplier,
        )
    )


@lru_cache(maxsize=64)
def _get_sample_inventory_cached(
    search_q: str | None,
    location_code: str | None,
    supplier_code: str | None,
    category: str | None,
    status: str | None,
    sort_by: str,
    sort_dir_lower: str,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    dataset = generate_sample_store()
    rows: list[dict[str, Any]] = []

    for rec in dataset.records:
        if location_code and rec.location_code != location_code:
            continue
        if supplier_code and rec.supplier_code != supplier_code:
            continue
        if category and rec.category != category:
            continue
        line = rec.baseline_replenishment
        if status and line.status_flag.value != status:
            continue
        if search_q and (
            search_q not in rec.sku.lower() and search_q not in rec.product_name.lower()
        ):
            continue

        p50_daily = (
            rec.forecast_result.points[0].p50 if rec.forecast_result.points else _ZERO
        )
        next_receipt = min(
            (
                po.expected_arrival_date
                for po in rec.replenishment_input.inbound_lines
                if po.confirmed and po.expected_arrival_date > dataset.as_of_date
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
        if rec.is_stale:
            exceptions.append("Snapshot >48h stale")

        rows.append(
            {
                "sku": rec.sku,
                "product_name": rec.product_name,
                "category": rec.category,
                "location_code": rec.location_code,
                "supplier_code": rec.supplier_code,
                "supplier_name": rec.supplier_name,
                "base_unit": rec.base_unit,
                "as_of_at": rec.as_of_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "is_stale": rec.is_stale,
                "physical_on_hand": str(rec.replenishment_input.physical_on_hand),
                "reserved_units": str(rec.replenishment_input.reserved_units),
                "unavailable_units": str(rec.replenishment_input.unavailable_units),
                "available_stock": str(line.available_stock),
                "eligible_inbound": str(line.eligible_inbound),
                "later_inbound": str(line.later_inbound),
                "next_receipt_date": next_receipt.isoformat() if next_receipt else None,
                "daily_demand_p50": str(p50_daily),
                "stock_cover_days": line.stock_cover_days,
                "recommended_order_qty": str(line.recommended_order_qty),
                "line_cost_minor": line.line_cost_minor,
                "unit_cost_minor": line.unit_cost_minor,
                "status_flag": line.status_flag.value,
                "exceptions": exceptions,
            }
        )

    reverse = sort_dir_lower == "desc"

    def _sort_key(item: dict[str, Any]) -> Any:
        if sort_by == "days_to_shortage":
            val = item["stock_cover_days"]
            return (val is None, val if val is not None else 999999.0, item["sku"])
        if sort_by == "line_cost_minor":
            return (item["line_cost_minor"], item["sku"])
        return (str(item.get(sort_by, "")), item["sku"])

    rows.sort(key=_sort_key, reverse=reverse)
    total = len(rows)
    start = max(0, (page - 1) * page_size)
    end = start + page_size
    return {
        "currency": dataset.currency,
        "as_of_date": dataset.as_of_date.isoformat(),
        "total": total,
        "page": page,
        "page_size": page_size,
        "items": rows[start:end],
    }


def get_sample_inventory(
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
    """Build `/api/v1/sample/inventory` paginated list from deterministic sample store."""
    search_q = (search.strip().lower() or None) if search else None
    return copy.deepcopy(
        _get_sample_inventory_cached(
            search_q,
            location_code,
            supplier_code,
            category,
            status,
            sort_by,
            sort_dir.lower(),
            max(1, page),
            max(1, page_size),
        )
    )


@lru_cache(maxsize=128)
def _get_sample_sku_projection_cached(
    sku: str,
    location_code: str | None,
    horizon_days: int,
    granularity: str,
) -> dict[str, Any] | None:
    dataset = generate_sample_store()
    rec = next(
        (
            r
            for r in dataset.records
            if r.sku == sku and (location_code is None or r.location_code == location_code)
        ),
        None,
    )
    if rec is None:
        return None

    f_res = (
        rec.forecast_result
        if horizon_days == 30 and granularity == "daily"
        else forecast_sku(
            rec.forecast_input,
            cutoff_date=dataset.as_of_date,
            horizon_days=horizon_days,
            granularity=granularity,
            random_seed=dataset.seed,
        )
    )

    sold_by_d: dict[date, Decimal] = {}
    ret_by_d: dict[date, Decimal] = {}
    promo_d: set[date] = set()
    stockout_d: set[date] = set()
    for obs in rec.forecast_input.observations:
        if obs.status == "sold":
            sold_by_d[obs.business_date] = sold_by_d.get(obs.business_date, _ZERO) + obs.quantity
            if obs.is_promo:
                promo_d.add(obs.business_date)
            if obs.stockout_censored:
                stockout_d.add(obs.business_date)
        elif obs.status == "returned":
            ret_by_d[obs.business_date] = ret_by_d.get(obs.business_date, _ZERO) + obs.quantity

    history_dates = sorted(sold_by_d.keys())[-60:]
    history = [
        {
            "date": d.isoformat(),
            "actual_sales": str(sold_by_d[d]),
            "returns": str(ret_by_d.get(d, _ZERO)),
            "is_promo": d in promo_d,
            "stockout_censored": d in stockout_d,
        }
        for d in history_dates
    ]

    return {
        "sku": rec.sku,
        "product_name": rec.product_name,
        "location_code": rec.location_code,
        "currency": dataset.currency,
        "cutoff_date": dataset.as_of_date.isoformat(),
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
            for pt in rec.baseline_replenishment.daily_ledger
        ],
        "replenishment": rec.baseline_replenishment.model_dump(mode="json"),
        "explanation": f_res.explanation.model_dump(mode="json"),
        "audit_history": [
            {
                "actor": "system",
                "action": "forecast_computed",
                "created_at": f"{dataset.as_of_date.isoformat()}T06:30:00Z",
                "detail": f"Selected {f_res.selected_model} ({f_res.demand_segment.value})",
            }
        ],
    }


def get_sample_sku_projection(
    sku: str,
    *,
    location_code: str | None = None,
    horizon_days: int = 30,
    granularity: str = "daily",
) -> dict[str, Any] | None:
    """Build `/api/v1/sample/inventory/{sku}/projection` payload for a sample SKU."""
    res = _get_sample_sku_projection_cached(sku, location_code, horizon_days, granularity)
    return copy.deepcopy(res) if res is not None else None


@lru_cache(maxsize=32)
def _get_sample_forecast_lab_cached(
    segment: str | None,
    horizon_days: int,
) -> dict[str, Any]:
    dataset = generate_sample_store()
    filtered_recs = [
        r
        for r in dataset.records
        if segment is None or r.forecast_result.demand_segment.value == segment
    ]

    grouped: dict[tuple[str, str], list[BacktestSummary]] = {}
    sku_results: list[dict[str, Any]] = []
    for rec in filtered_recs:
        f_res = (
            rec.forecast_result
            if horizon_days == 30
            else forecast_sku(
                rec.forecast_input,
                cutoff_date=dataset.as_of_date,
                horizon_days=horizon_days,
                random_seed=dataset.seed,
            )
        )
        win_bt = next(
            (bt for bt in f_res.backtest_metrics if bt.is_winner),
            f_res.backtest_metrics[0] if f_res.backtest_metrics else None,
        )
        dumped_fc = f_res.model_dump(mode="json")
        dumped_fc["product_name"] = rec.product_name
        dumped_fc["history_days"] = f_res.explanation.history_days
        dumped_fc["mae"] = win_bt.mae if win_bt else None
        dumped_fc["wape"] = win_bt.wape if win_bt else None
        dumped_fc["signed_bias"] = win_bt.signed_bias if win_bt else None
        dumped_fc["interval_coverage"] = win_bt.interval_coverage if win_bt else None
        sku_results.append(dumped_fc)
        for bt in f_res.backtest_metrics:
            grouped.setdefault((bt.model_name, bt.demand_segment.value), []).append(bt)

    models_out: list[dict[str, Any]] = []
    for (m_name, seg_val), entries in sorted(grouped.items()):
        wapes = [e.wape for e in entries if e.wape is not None]
        covs = [e.interval_coverage for e in entries if e.interval_coverage is not None]
        fills = [e.sim_fill_rate for e in entries if e.sim_fill_rate is not None]
        models_out.append(
            {
                "model_name": m_name,
                "baseline_name": entries[0].baseline_name,
                "demand_segment": seg_val,
                "horizon_days": entries[0].horizon_days,
                "mae": round(sum(e.mae for e in entries) / len(entries), 4),
                "wape": round(sum(wapes) / len(wapes), 4) if wapes else None,
                "signed_bias": round(sum(e.signed_bias for e in entries) / len(entries), 4),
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

    return {
        "run_id": f"sample-{dataset.seed}",
        "cutoff_date": dataset.as_of_date.isoformat(),
        "horizon_days": horizon_days,
        "data_version": dataset.data_version,
        "random_seed": dataset.seed,
        "segments": [s.value for s in DemandSegment],
        "models": models_out,
        "sku_results": sku_results,
    }


def get_sample_forecast_lab(
    *,
    segment: str | None = None,
    horizon_days: int = 30,
) -> dict[str, Any]:
    """Build `/api/v1/sample/forecast-lab` aggregated backtest comparison across sample SKUs."""
    seg_key = None if segment in (None, "", "all") else segment
    return copy.deepcopy(_get_sample_forecast_lab_cached(seg_key, horizon_days))


@lru_cache(maxsize=1)
def _get_sample_suppliers_cached() -> dict[str, Any]:
    dataset = generate_sample_store()
    return {
        "currency": dataset.currency,
        "as_of_date": dataset.as_of_date.isoformat(),
        "suppliers": dataset.supplier_metadata,
    }


def get_sample_suppliers() -> dict[str, Any]:
    """Return sample supplier catalog metadata with INR policies and observed delay metrics."""
    return copy.deepcopy(_get_sample_suppliers_cached())
