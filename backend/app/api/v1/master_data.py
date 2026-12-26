"""Products, locations, suppliers, stock snapshots, purchase orders, and receipts routes."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import WorkspaceContext, get_workspace_context, require_roles
from app.auth.service import record_audit_event
from app.core.errors import AppError
from app.db.base import utcnow
from app.db.models import (
    InventoryMovement,
    Location,
    POLine,
    POReceipt,
    Product,
    PurchaseOrder,
    StockSnapshot,
    Supplier,
    SupplierProduct,
)
from app.db.plan_state import mark_active_plans_stale
from app.db.session import get_db

router = APIRouter(tags=["master-data"])


class ProductCreateBody(BaseModel):
    sku: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=255)
    category: str = "General"
    base_unit: str = "unit"
    currency: str | None = None
    selling_price_minor: int | None = Field(default=None, ge=0)
    shelf_life_days: int | None = Field(default=None, gt=0)
    supplier_code: str | None = None
    purchase_unit: str | None = None
    unit_conversion_factor: Decimal = Field(default=Decimal("1"), gt=0)
    moq_units: Decimal = Field(default=Decimal("1"), ge=0)
    pack_size_units: Decimal = Field(default=Decimal("1"), gt=0)
    unit_cost_minor: int | None = Field(default=None, ge=0)


class LocationCreateBody(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    location_type: str = "warehouse"
    timezone: str | None = None


class SupplierCreateBody(BaseModel):
    code: str | None = Field(default=None, min_length=1, max_length=64)
    supplier_code: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    supplier_name: str | None = Field(default=None, min_length=1, max_length=200)
    currency: str | None = None
    lead_time_days: int | None = Field(default=None, ge=0)
    contractual_lead_time_days: int | None = Field(default=None, ge=0)
    calendar_type: str = "calendar_days"
    min_order_value_minor: int = Field(default=0, ge=0)
    landed_charge_minor: int = Field(default=0, ge=0)


class StockCreateBody(BaseModel):
    sku: str
    location_code: str
    as_of_at: datetime | None = None
    physical_on_hand: Decimal = Field(ge=0)
    reserved_units: Decimal = Field(default=Decimal("0"), ge=0)
    unavailable_units: Decimal = Field(default=Decimal("0"), ge=0)


class POLineCreateBody(BaseModel):
    po_line_ref: str = "1"
    sku: str
    ordered_qty: Decimal = Field(gt=0)
    unit: str = "unit"
    unit_conversion_factor: Decimal = Field(default=Decimal("1"), gt=0)
    unit_cost_minor: int | None = Field(default=None, ge=0)
    expected_arrival_date: date


class PurchaseOrderCreateBody(BaseModel):
    po_number: str
    supplier_code: str
    location_code: str
    order_date: date
    expected_arrival_date: date | None = None
    currency: str | None = None
    lines: list[POLineCreateBody] = Field(min_length=1)


class ReceiptCreateBody(BaseModel):
    po_number: str
    po_line_ref: str = "1"
    receipt_ref: str
    received_qty: Decimal = Field(gt=0)
    received_at: datetime | None = None


@router.get("/products")
def list_products(
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    products = list(
        db.scalars(
            select(Product).where(Product.org_id == ctx.org.id).order_by(Product.sku.asc())
        ).all()
    )
    return {
        "items": [
            {
                "id": str(p.id),
                "sku": p.sku,
                "name": p.name,
                "category": p.category,
                "base_unit": p.base_unit,
                "status": p.status,
                "currency": p.currency,
                "selling_price_minor": p.selling_price_minor,
            }
            for p in products
        ]
    }


@router.post("/products", status_code=status.HTTP_201_CREATED)
def create_product(
    body: ProductCreateBody,
    ctx: WorkspaceContext = Depends(require_roles("owner", "planner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    currency = (body.currency or ctx.org.currency).upper()
    if currency != ctx.org.currency:
        raise AppError(
            422,
            "CURRENCY_MISMATCH",
            f"Product currency '{currency}' mismatches workspace '{ctx.org.currency}'.",
        )
    prod = db.scalar(
        select(Product).where(Product.org_id == ctx.org.id, Product.sku == body.sku)
    )
    if prod is None:
        prod = Product(
            org_id=ctx.org.id,
            sku=body.sku,
            name=body.name,
            category=body.category,
            base_unit=body.base_unit,
            currency=currency,
            selling_price_minor=body.selling_price_minor,
            shelf_life_days=body.shelf_life_days,
        )
        db.add(prod)
        db.flush()
    else:
        prod.name = body.name
        prod.category = body.category
        prod.base_unit = body.base_unit
        prod.selling_price_minor = body.selling_price_minor

    if body.supplier_code:
        sup = db.scalar(
            select(Supplier).where(
                Supplier.org_id == ctx.org.id, Supplier.code == body.supplier_code
            )
        )
        if sup is None:
            raise AppError(404, "NOT_FOUND", f"Supplier '{body.supplier_code}' not found.")
        sp = db.scalar(
            select(SupplierProduct).where(
                SupplierProduct.org_id == ctx.org.id,
                SupplierProduct.supplier_id == sup.id,
                SupplierProduct.product_id == prod.id,
            )
        )
        if sp is None:
            sp = SupplierProduct(
                org_id=ctx.org.id,
                supplier_id=sup.id,
                product_id=prod.id,
                purchase_unit=body.purchase_unit or body.base_unit,
                unit_conversion_factor=body.unit_conversion_factor,
                moq_units=body.moq_units,
                pack_size_units=body.pack_size_units,
                unit_cost_minor=body.unit_cost_minor,
                currency=currency,
            )
            db.add(sp)
        else:
            sp.unit_cost_minor = body.unit_cost_minor
            sp.moq_units = body.moq_units
            sp.pack_size_units = body.pack_size_units

    db.commit()
    db.refresh(prod)
    return {"product": {"id": str(prod.id), "sku": prod.sku, "name": prod.name}}


@router.get("/locations")
def list_locations(
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    locs = list(
        db.scalars(
            select(Location).where(Location.org_id == ctx.org.id).order_by(Location.code.asc())
        ).all()
    )
    return {
        "items": [
            {
                "id": str(loc.id),
                "code": loc.code,
                "name": loc.name,
                "location_type": loc.location_type,
                "timezone": loc.timezone or ctx.org.timezone,
                "is_active": loc.is_active,
            }
            for loc in locs
        ]
    }


@router.post("/locations", status_code=status.HTTP_201_CREATED)
def create_location(
    body: LocationCreateBody,
    ctx: WorkspaceContext = Depends(require_roles("owner", "planner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    existing = db.scalar(
        select(Location).where(Location.org_id == ctx.org.id, Location.code == body.code)
    )
    if existing is not None:
        raise AppError(409, "CONFLICT_IDEMPOTENCY", f"Location '{body.code}' already exists.")
    loc = Location(
        org_id=ctx.org.id,
        code=body.code,
        name=body.name,
        location_type=body.location_type,
        timezone=body.timezone or ctx.org.timezone,
    )
    db.add(loc)
    db.commit()
    db.refresh(loc)
    return {"location": {"id": str(loc.id), "code": loc.code, "name": loc.name}}


@router.get("/suppliers")
def list_suppliers(
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    sups = list(
        db.scalars(
            select(Supplier).where(Supplier.org_id == ctx.org.id).order_by(Supplier.code.asc())
        ).all()
    )
    links = list(
        db.scalars(select(SupplierProduct).where(SupplierProduct.org_id == ctx.org.id)).all()
    )
    prod_map = {
        p.id: p
        for p in db.scalars(select(Product).where(Product.org_id == ctx.org.id)).all()
    }
    out = []
    for sup in sups:
        sup_links = [lk for lk in links if lk.supplier_id == sup.id]
        delay = float(sup.observed_avg_delay_days)
        catalog_mappings = []
        for lk in sup_links:
            prod = prod_map.get(lk.product_id)
            if prod:
                catalog_mappings.append(
                    {
                        "sku": prod.sku,
                        "product_name": prod.name,
                        "base_unit": prod.base_unit,
                        "purchase_unit": lk.purchase_unit,
                        "unit_conversion_factor": str(lk.unit_conversion_factor),
                        "moq_units": str(lk.moq_units),
                        "pack_size_units": str(lk.pack_size_units),
                        "unit_cost_minor": lk.unit_cost_minor,
                        "currency": lk.currency,
                    }
                )
        out.append(
            {
                "id": str(sup.id),
                "supplier_code": sup.code,
                "supplier_name": sup.name,
                "currency": sup.currency,
                "lead_time_days": sup.lead_time_days,
                "contractual_lead_time_days": sup.lead_time_days,
                "observed_avg_lead_time_days": round(sup.lead_time_days + delay, 1)
                if delay > 0
                else None,
                "observed_avg_delay_days": delay,
                "observed_delay_days": delay if delay > 0 else None,
                "calendar_type": sup.calendar_type,
                "min_order_value_minor": sup.min_order_value_minor,
                "landed_charge_minor": sup.landed_charge_minor,
                "sku_count": len(sup_links),
                "catalog_mappings": catalog_mappings,
                "cost_history": [
                    entry for lk in sup_links for entry in (lk.cost_history_json or [])
                ][:20],
            }
        )
    return {"currency": ctx.org.currency, "suppliers": out}


@router.post("/suppliers", status_code=status.HTTP_201_CREATED)
def create_supplier(
    body: SupplierCreateBody,
    ctx: WorkspaceContext = Depends(require_roles("owner", "planner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    sup_code = (body.code or body.supplier_code or "").strip()
    sup_name = (body.name or body.supplier_name or "").strip()
    if not sup_code or not sup_name:
        raise AppError(422, "VALIDATION_ERROR", "Supplier code and name are required.")
    lt_days = (
        body.lead_time_days
        if body.lead_time_days is not None
        else (body.contractual_lead_time_days if body.contractual_lead_time_days is not None else 7)
    )
    currency = (body.currency or ctx.org.currency).upper()
    if currency != ctx.org.currency:
        raise AppError(
            422,
            "CURRENCY_MISMATCH",
            f"Supplier currency '{currency}' mismatches workspace '{ctx.org.currency}'.",
        )
    if body.calendar_type not in {"calendar_days", "working_days"}:
        raise AppError(422, "VALIDATION_ERROR", "Invalid calendar_type.")
    sup = Supplier(
        org_id=ctx.org.id,
        code=sup_code,
        name=sup_name,
        currency=currency,
        lead_time_days=lt_days,
        calendar_type=body.calendar_type,
        min_order_value_minor=body.min_order_value_minor,
        landed_charge_minor=body.landed_charge_minor,
    )
    db.add(sup)
    db.commit()
    db.refresh(sup)
    return {"supplier": {"id": str(sup.id), "code": sup.code, "name": sup.name}}


@router.get("/stock")
def list_stock_snapshots(
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = db.execute(
        select(StockSnapshot, Product.sku, Location.code)
        .join(Product, Product.id == StockSnapshot.product_id)
        .join(Location, Location.id == StockSnapshot.location_id)
        .where(StockSnapshot.org_id == ctx.org.id, StockSnapshot.is_reversed.is_(False))
        .order_by(StockSnapshot.as_of_at.desc())
        .limit(500)
    ).all()
    return {
        "items": [
            {
                "id": str(snap.id),
                "sku": sku,
                "location_code": loc_code,
                "as_of_at": snap.as_of_at.isoformat(),
                "physical_on_hand": str(snap.physical_on_hand),
                "reserved_units": str(snap.reserved_units),
                "unavailable_units": str(snap.unavailable_units),
            }
            for snap, sku, loc_code in rows
        ]
    }


@router.post("/stock", status_code=status.HTTP_201_CREATED)
def upsert_stock_snapshot(
    body: StockCreateBody,
    ctx: WorkspaceContext = Depends(require_roles("owner", "planner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    prod = db.scalar(
        select(Product).where(Product.org_id == ctx.org.id, Product.sku == body.sku)
    )
    if prod is None:
        raise AppError(404, "NOT_FOUND", f"Product '{body.sku}' not found.")
    loc = db.scalar(
        select(Location).where(Location.org_id == ctx.org.id, Location.code == body.location_code)
    )
    if loc is None:
        raise AppError(404, "NOT_FOUND", f"Location '{body.location_code}' not found.")

    ts = body.as_of_at or utcnow()
    snap = StockSnapshot(
        org_id=ctx.org.id,
        product_id=prod.id,
        location_id=loc.id,
        source_ref="api",
        as_of_at=ts,
        as_of_date=ts.date(),
        physical_on_hand=body.physical_on_hand,
        reserved_units=body.reserved_units,
        unavailable_units=body.unavailable_units,
        unit=prod.base_unit,
    )
    db.add(snap)
    marked_stale = mark_active_plans_stale(
        db,
        org_id=ctx.org.id,
        actor_user_id=ctx.user.id,
        actor_label=ctx.user.email,
        reason=f"Stock snapshot updated for {prod.sku} at {loc.code}.",
    )
    record_audit_event(
        db,
        org_id=ctx.org.id,
        actor_user_id=ctx.user.id,
        actor_label=ctx.user.email,
        action="stock_snapshot_recorded",
        resource_type="stock_snapshot",
        resource_id=str(snap.id),
        details={"sku": prod.sku, "location": loc.code, "stale_plans": [str(i) for i in marked_stale]},
    )
    db.commit()
    db.refresh(snap)
    return {
        "snapshot": {
            "id": str(snap.id),
            "sku": prod.sku,
            "location_code": loc.code,
            "as_of_at": snap.as_of_at.isoformat(),
            "physical_on_hand": str(snap.physical_on_hand),
        },
        "plans_marked_stale": [str(i) for i in marked_stale],
    }


@router.get("/purchase-orders")
def list_purchase_orders(
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    pos = list(
        db.scalars(
            select(PurchaseOrder)
            .where(PurchaseOrder.org_id == ctx.org.id, PurchaseOrder.is_reversed.is_(False))
            .order_by(PurchaseOrder.order_date.desc())
        ).all()
    )
    return {
        "items": [
            {
                "id": str(po.id),
                "po_number": po.po_number,
                "status": po.status,
                "currency": po.currency,
                "order_date": po.order_date.isoformat(),
                "expected_arrival_date": (
                    po.expected_arrival_date.isoformat() if po.expected_arrival_date else None
                ),
            }
            for po in pos
        ]
    }


@router.post("/purchase-orders", status_code=status.HTTP_201_CREATED)
def create_purchase_order(
    body: PurchaseOrderCreateBody,
    ctx: WorkspaceContext = Depends(require_roles("owner", "planner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    currency = (body.currency or ctx.org.currency).upper()
    if currency != ctx.org.currency:
        raise AppError(
            422,
            "CURRENCY_MISMATCH",
            f"PO currency '{currency}' mismatches workspace '{ctx.org.currency}'.",
        )
    sup = db.scalar(
        select(Supplier).where(Supplier.org_id == ctx.org.id, Supplier.code == body.supplier_code)
    )
    if sup is None:
        raise AppError(404, "NOT_FOUND", f"Supplier '{body.supplier_code}' not found.")
    loc = db.scalar(
        select(Location).where(Location.org_id == ctx.org.id, Location.code == body.location_code)
    )
    if loc is None:
        raise AppError(404, "NOT_FOUND", f"Location '{body.location_code}' not found.")

    po = PurchaseOrder(
        org_id=ctx.org.id,
        supplier_id=sup.id,
        location_id=loc.id,
        po_number=body.po_number,
        currency=currency,
        order_date=body.order_date,
        expected_arrival_date=body.expected_arrival_date or body.lines[0].expected_arrival_date,
        status="confirmed",
    )
    db.add(po)
    db.flush()

    for ln in body.lines:
        prod = db.scalar(select(Product).where(Product.org_id == ctx.org.id, Product.sku == ln.sku))
        if prod is None:
            raise AppError(404, "NOT_FOUND", f"Product '{ln.sku}' not found.")
        db.add(
            POLine(
                org_id=ctx.org.id,
                purchase_order_id=po.id,
                product_id=prod.id,
                po_line_ref=ln.po_line_ref,
                ordered_qty=ln.ordered_qty,
                unit=ln.unit,
                unit_conversion_factor=ln.unit_conversion_factor,
                unit_cost_minor=ln.unit_cost_minor,
                expected_arrival_date=ln.expected_arrival_date,
            )
        )

    mark_active_plans_stale(
        db,
        org_id=ctx.org.id,
        actor_user_id=ctx.user.id,
        actor_label=ctx.user.email,
        reason=f"Purchase order {po.po_number} created.",
    )
    db.commit()
    db.refresh(po)
    return {"purchase_order": {"id": str(po.id), "po_number": po.po_number, "status": po.status}}


@router.post("/receipts", status_code=status.HTTP_201_CREATED)
def record_po_receipt(
    body: ReceiptCreateBody,
    ctx: WorkspaceContext = Depends(require_roles("owner", "planner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    po = db.scalar(
        select(PurchaseOrder).where(
            PurchaseOrder.org_id == ctx.org.id, PurchaseOrder.po_number == body.po_number
        )
    )
    if po is None:
        raise AppError(404, "NOT_FOUND", f"Purchase order '{body.po_number}' not found.")
    pol = db.scalar(
        select(POLine).where(
            POLine.org_id == ctx.org.id,
            POLine.purchase_order_id == po.id,
            POLine.po_line_ref == body.po_line_ref,
        )
    )
    if pol is None:
        raise AppError(404, "NOT_FOUND", f"PO line '{body.po_line_ref}' not found.")

    existing = db.scalar(
        select(POReceipt).where(
            POReceipt.org_id == ctx.org.id,
            POReceipt.receipt_ref == body.receipt_ref,
            POReceipt.po_line_id == pol.id,
        )
    )
    if existing is not None:
        return {"receipt": {"id": str(existing.id), "receipt_ref": existing.receipt_ref}}

    ts = body.received_at or utcnow()
    receipt = POReceipt(
        org_id=ctx.org.id,
        purchase_order_id=po.id,
        po_line_id=pol.id,
        receipt_ref=body.receipt_ref,
        received_qty=body.received_qty,
        received_at=ts,
        created_by_user_id=ctx.user.id,
    )
    db.add(receipt)
    pol.received_qty = Decimal(pol.received_qty) + body.received_qty
    if pol.received_qty >= pol.ordered_qty - pol.cancelled_qty:
        po.status = "received"
    else:
        po.status = "partially_received"

    db.add(
        InventoryMovement(
            org_id=ctx.org.id,
            product_id=pol.product_id,
            location_id=po.location_id,
            movement_type="receipt",
            quantity_delta=body.received_qty * Decimal(pol.unit_conversion_factor),
            reference_type="po_receipt",
            reference_id=body.receipt_ref,
            occurred_at=ts,
        )
    )
    mark_active_plans_stale(
        db,
        org_id=ctx.org.id,
        actor_user_id=ctx.user.id,
        actor_label=ctx.user.email,
        reason=f"Receipt {body.receipt_ref} recorded on PO {po.po_number}.",
    )
    db.commit()
    db.refresh(receipt)
    return {"receipt": {"id": str(receipt.id), "receipt_ref": receipt.receipt_ref}}
