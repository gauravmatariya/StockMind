"""Ingestion batch upload, preview, idempotent atomic commit, rejected CSV, and reversal."""

from __future__ import annotations

import csv
import hashlib
import io
import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.auth.service import record_audit_event
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import neutralize_formula_cell
from app.db.base import utcnow
from app.db.models import (
    AsyncJob,
    ImportBatch,
    ImportRowIssue,
    InventoryMovement,
    Location,
    Order,
    OrderLine,
    Organisation,
    POLine,
    Product,
    Profile,
    PurchaseOrder,
    Return,
    SkuUnitMapping,
    StockPolicy,
    StockSnapshot,
    Supplier,
    SupplierProduct,
)
from app.db.plan_state import mark_active_plans_stale
from app.ingestion.parser import (
    detect_ambiguous_dates,
    parse_bool_flag,
    parse_date_value,
    parse_datetime_utc,
    parse_localized_decimal,
    parse_tabular_file,
    suggest_column_mapping,
    validate_upload_file,
)
from app.ingestion.templates import TEMPLATE_SPECS


@dataclass(slots=True)
class EvaluatedBatch:
    total_rows: int
    accepted_rows: list[dict[str, Any]]
    duplicate_rows: int
    issues: list[dict[str, Any]]
    proposed_changes: dict[str, Any]


def _get_batch_for_org(db: Session, org_id: uuid.UUID, batch_id: uuid.UUID) -> ImportBatch:
    batch = db.get(ImportBatch, batch_id)
    if batch is None:
        raise AppError(404, "NOT_FOUND", "Import batch not found.")
    if batch.org_id != org_id:
        raise AppError(403, "TENANT_ACCESS_DENIED", "Import batch belongs to another workspace.")
    return batch


def create_import_upload(
    db: Session,
    *,
    org: Organisation,
    actor: Profile,
    dataset_type: str,
    filename: str,
    content: bytes,
    sheet_name: str | None = None,
) -> ImportBatch:
    """Validate and persist an uploaded CSV/XLSX file for mapping and preview."""
    if dataset_type not in TEMPLATE_SPECS:
        raise AppError(422, "VALIDATION_ERROR", f"Unsupported dataset_type '{dataset_type}'.")
    settings = get_settings()
    file_format = validate_upload_file(filename, content, max_bytes=settings.MAX_UPLOAD_BYTES)
    parsed = parse_tabular_file(
        file_format=file_format,
        content=content,
        sheet_name=sheet_name,
        max_rows=settings.MAX_IMPORT_ROWS,
    )
    suggested = suggest_column_mapping(dataset_type, parsed.headers)
    ambiguous = detect_ambiguous_dates(parsed.rows, suggested)

    batch = ImportBatch(
        org_id=org.id,
        dataset_type=dataset_type,
        filename=filename[:255],
        file_format=file_format,
        file_hash_sha256=hashlib.sha256(content).hexdigest(),
        file_bytes=content,
        sheets_json=parsed.sheets,
        selected_sheet=parsed.selected_sheet,
        detected_columns_json=parsed.headers,
        column_mapping_json=suggested,
        ambiguous_dates_json=ambiguous,
        status="uploaded",
        total_rows=len(parsed.rows),
        created_by_user_id=actor.id,
    )
    db.add(batch)
    db.flush()

    record_audit_event(
        db,
        org_id=org.id,
        actor_user_id=actor.id,
        actor_label=actor.email,
        action="import_uploaded",
        resource_type="import_batch",
        resource_id=str(batch.id),
        details={
            "dataset_type": dataset_type,
            "filename": batch.filename,
            "total_rows": batch.total_rows,
        },
    )
    db.commit()
    db.refresh(batch)
    return batch


def _get_mapped(row: dict[str, Any], mapping: dict[str, str], field: str) -> Any:
    col = mapping.get(field)
    if not col:
        return None
    val = row.get(col)
    if isinstance(val, str):
        stripped = val.strip()
        return stripped if stripped != "" else None
    return val


def _evaluate_batch_rows(
    db: Session,
    *,
    org: Organisation,
    batch: ImportBatch,
    mapping: dict[str, str],
    date_format_preference: str | None,
    sheet_name: str | None,
) -> EvaluatedBatch:
    if not batch.file_bytes:
        raise AppError(422, "VALIDATION_ERROR", "Upload binary content is missing.")

    parsed = parse_tabular_file(
        file_format=batch.file_format,
        content=batch.file_bytes,
        sheet_name=sheet_name or batch.selected_sheet,
        max_rows=get_settings().MAX_IMPORT_ROWS,
    )
    ambiguous = detect_ambiguous_dates(parsed.rows, mapping)
    batch.ambiguous_dates_json = ambiguous
    if ambiguous and date_format_preference not in {"DMY", "MDY"}:
        raise AppError(
            422,
            "AMBIGUOUS_DATE_FORMAT",
            "Ambiguous DD/MM vs MM/DD dates detected; confirm date_format_preference ('DMY' or 'MDY').",
            details={
                "ambiguous_dates": ambiguous,
                "required_field": "date_format_preference",
                "allowed_values": ["DMY", "MDY"],
            },
        )

    existing_products = {
        p.sku: p for p in db.scalars(select(Product).where(Product.org_id == org.id)).all()
    }
    existing_unit_maps = {
        (m.product_id, m.from_unit.lower()): m
        for m in db.scalars(select(SkuUnitMapping).where(SkuUnitMapping.org_id == org.id)).all()
    }
    existing_line_ids = set(
        db.scalars(select(OrderLine.external_line_id).where(OrderLine.org_id == org.id)).all()
    )
    existing_return_ids = set(
        db.scalars(select(Return.external_return_id).where(Return.org_id == org.id)).all()
    )
    existing_snapshots: set[tuple[str, str, datetime]] = set()
    if batch.dataset_type == "stock_snapshot":
        snap_rows = db.execute(
            select(Product.sku, Location.code, StockSnapshot.as_of_at)
            .join(Product, Product.id == StockSnapshot.product_id)
            .join(Location, Location.id == StockSnapshot.location_id)
            .where(StockSnapshot.org_id == org.id)
        ).all()
        for sku_s, loc_s, ts in snap_rows:
            existing_snapshots.add((sku_s, loc_s, ts.replace(tzinfo=None)))

    existing_po_lines: set[tuple[str, str]] = set()
    if batch.dataset_type == "open_pos":
        po_rows = db.execute(
            select(PurchaseOrder.po_number, POLine.po_line_ref)
            .join(PurchaseOrder, PurchaseOrder.id == POLine.purchase_order_id)
            .where(POLine.org_id == org.id)
        ).all()
        existing_po_lines = {(pn, ref) for pn, ref in po_rows}

    accepted: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    duplicate_rows = 0
    seen_batch_keys: set[str] = set()
    sales_occ_counter: dict[tuple[str, str, str], int] = {}

    for row in parsed.rows:
        row_num = int(row["_row_number"])
        raw_clean = {k: v for k, v in row.items() if k != "_row_number"}

        if row_num in parsed.formula_cells_by_row:
            bad_cols = ", ".join(c for c, _ in parsed.formula_cells_by_row[row_num])
            issues.append(
                {
                    "row_number": row_num,
                    "severity": "error",
                    "code": "UNSAFE_SPREADSHEET_FORMULA",
                    "field_name": bad_cols,
                    "message": f"Unsafe formula expression rejected in column(s): {bad_cols}",
                    "raw_row": raw_clean,
                }
            )
            continue

        try:
            normalized, dedup_key, is_dup = _validate_single_row(
                dataset_type=batch.dataset_type,
                org=org,
                row=row,
                mapping=mapping,
                date_pref=date_format_preference,
                existing_products=existing_products,
                existing_unit_maps=existing_unit_maps,
                existing_line_ids=existing_line_ids,
                existing_return_ids=existing_return_ids,
                existing_snapshots=existing_snapshots,
                existing_po_lines=existing_po_lines,
                sales_occ_counter=sales_occ_counter,
            )
        except AppError as err:
            issues.append(
                {
                    "row_number": row_num,
                    "severity": "error",
                    "code": err.code,
                    "field_name": err.details.get("field") if err.details else None,
                    "message": err.message,
                    "raw_row": raw_clean,
                }
            )
            continue
        except ValueError as err:
            issues.append(
                {
                    "row_number": row_num,
                    "severity": "error",
                    "code": "VALIDATION_ERROR",
                    "field_name": None,
                    "message": str(err),
                    "raw_row": raw_clean,
                }
            )
            continue

        if dedup_key and dedup_key in seen_batch_keys:
            is_dup = True
        if is_dup:
            duplicate_rows += 1
            continue
        if dedup_key:
            seen_batch_keys.add(dedup_key)
        accepted.append(normalized)

    proposed_changes = {
        "dataset_type": batch.dataset_type,
        "new_or_updated_records": len(accepted),
        "skipped_duplicates": duplicate_rows,
        "rejected_rows": len(issues),
    }
    return EvaluatedBatch(
        total_rows=len(parsed.rows),
        accepted_rows=accepted,
        duplicate_rows=duplicate_rows,
        issues=issues,
        proposed_changes=proposed_changes,
    )


def _validate_single_row(
    *,
    dataset_type: str,
    org: Organisation,
    row: dict[str, Any],
    mapping: dict[str, str],
    date_pref: str | None,
    existing_products: dict[str, Product],
    existing_unit_maps: dict[tuple[uuid.UUID, str], SkuUnitMapping],
    existing_line_ids: set[str],
    existing_return_ids: set[str],
    existing_snapshots: set[tuple[str, str, datetime]],
    existing_po_lines: set[tuple[str, str]],
    sales_occ_counter: dict[tuple[str, str, str], int],
) -> tuple[dict[str, Any], str | None, bool]:
    if dataset_type == "sales_history":
        sku = _get_mapped(row, mapping, "sku")
        loc = _get_mapped(row, mapping, "location_code") or "MAIN-WH"
        sale_date = parse_date_value(_get_mapped(row, mapping, "sale_date"), preference=date_pref)
        qty = parse_localized_decimal(_get_mapped(row, mapping, "quantity"))
        if not sku:
            raise AppError(422, "VALIDATION_ERROR", "Missing required SKU.", {"field": "sku"})
        if sale_date is None:
            raise AppError(422, "VALIDATION_ERROR", "Missing required sale_date.", {"field": "sale_date"})
        if qty is None:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Blank quantity cell cannot be coerced to zero.",
                {"field": "quantity"},
            )
        if qty < Decimal("0"):
            raise AppError(
                422, "VALIDATION_ERROR", "Sales quantity must be non-negative.", {"field": "quantity"}
            )

        currency = (_get_mapped(row, mapping, "currency") or org.currency).upper()
        if currency != org.currency:
            raise AppError(
                422,
                "CURRENCY_MISMATCH",
                f"Currency '{currency}' does not match workspace currency '{org.currency}'.",
                {"field": "currency"},
            )

        unit = str(_get_mapped(row, mapping, "unit") or org.default_unit).strip()
        prod = existing_products.get(str(sku))
        if prod is not None and unit.lower() != prod.base_unit.lower():
            unit_map = existing_unit_maps.get((prod.id, unit.lower()))
            if unit_map is None:
                raise AppError(
                    422,
                    "UNIT_MISMATCH",
                    f"Unit '{unit}' incompatible with SKU base unit '{prod.base_unit}'.",
                    {"field": "unit"},
                )
            qty = qty * unit_map.conversion_factor
            unit = prod.base_unit

        price_minor_dec = parse_localized_decimal(_get_mapped(row, mapping, "unit_price_minor"))
        if price_minor_dec is None:
            price_major = parse_localized_decimal(_get_mapped(row, mapping, "unit_price"))
            if price_major is not None:
                price_minor_dec = (price_major * Decimal("100")).quantize(Decimal("1"))
        unit_price_minor = int(price_minor_dec) if price_minor_dec is not None else None
        if unit_price_minor is not None and unit_price_minor < 0:
            raise AppError(422, "VALIDATION_ERROR", "unit_price_minor must be >= 0.")

        status = str(_get_mapped(row, mapping, "status") or "sold").lower()
        if status not in {"sold", "cancelled", "returned"}:
            raise AppError(422, "VALIDATION_ERROR", f"Invalid line status '{status}'.")

        ext_order_id = _get_mapped(row, mapping, "external_order_id")
        ext_line_id = _get_mapped(row, mapping, "external_line_id")
        if not ext_line_id:
            if ext_order_id:
                ext_line_id = f"{ext_order_id}:{sku}:{loc}:{sale_date.isoformat()}"
            else:
                occ_key = (sale_date.isoformat(), str(sku), str(loc))
                occ_idx = sales_occ_counter.get(occ_key, 0) + 1
                sales_occ_counter[occ_key] = occ_idx
                ext_line_id = f"auto:{sale_date.isoformat()}:{sku}:{loc}:{occ_idx}"
                ext_order_id = f"ORD-{sale_date.isoformat()}-{loc}"
        elif not ext_order_id:
            ext_order_id = f"ORD-{ext_line_id}"

        is_dup = str(ext_line_id) in existing_line_ids or str(ext_line_id) in existing_return_ids
        return (
            {
                "external_line_id": str(ext_line_id),
                "external_order_id": str(ext_order_id),
                "sale_date": sale_date.isoformat(),
                "sku": str(sku),
                "location_code": str(loc),
                "quantity": str(qty),
                "unit": unit,
                "unit_price_minor": unit_price_minor,
                "currency": currency,
                "status": status,
                "is_promo": parse_bool_flag(_get_mapped(row, mapping, "is_promo"), False),
                "stockout_censored": parse_bool_flag(
                    _get_mapped(row, mapping, "stockout_censored"), False
                ),
            },
            str(ext_line_id),
            is_dup,
        )

    if dataset_type == "stock_snapshot":
        sku = _get_mapped(row, mapping, "sku")
        loc = _get_mapped(row, mapping, "location_code") or "MAIN-WH"
        as_of_at = parse_datetime_utc(_get_mapped(row, mapping, "as_of_at"), preference=date_pref)
        on_hand = parse_localized_decimal(_get_mapped(row, mapping, "physical_on_hand"))
        reserved = parse_localized_decimal(_get_mapped(row, mapping, "reserved_units"))
        unavailable = parse_localized_decimal(_get_mapped(row, mapping, "unavailable_units"))

        if not sku:
            raise AppError(422, "VALIDATION_ERROR", "Missing required SKU.", {"field": "sku"})
        if as_of_at is None:
            raise AppError(422, "VALIDATION_ERROR", "Missing required as_of_at.", {"field": "as_of_at"})
        if on_hand is None:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Blank physical_on_hand cannot be coerced to zero.",
                {"field": "physical_on_hand"},
            )
        if on_hand < Decimal("0"):
            raise AppError(422, "VALIDATION_ERROR", "physical_on_hand must be >= 0.")

        res_val = reserved if reserved is not None else Decimal("0")
        unavail_val = unavailable if unavailable is not None else Decimal("0")
        if res_val < 0 or unavail_val < 0:
            raise AppError(422, "VALIDATION_ERROR", "Reserved/unavailable units must be >= 0.")

        dedup_tuple = (str(sku), str(loc), as_of_at.replace(tzinfo=None))
        is_dup = dedup_tuple in existing_snapshots
        return (
            {
                "sku": str(sku),
                "location_code": str(loc),
                "as_of_at": as_of_at.isoformat(),
                "physical_on_hand": str(on_hand),
                "reserved_units": str(res_val),
                "unavailable_units": str(unavail_val),
                "unit": str(_get_mapped(row, mapping, "unit") or org.default_unit).strip(),
            },
            f"{sku}|{loc}|{as_of_at.isoformat()}",
            is_dup,
        )

    if dataset_type == "products_suppliers":
        sku = _get_mapped(row, mapping, "sku")
        if not sku:
            raise AppError(422, "VALIDATION_ERROR", "Missing required SKU.", {"field": "sku"})
        currency = (_get_mapped(row, mapping, "currency") or org.currency).upper()
        if currency != org.currency:
            raise AppError(
                422,
                "CURRENCY_MISMATCH",
                f"Currency '{currency}' does not match workspace currency '{org.currency}'.",
                {"field": "currency"},
            )
        cost_minor_dec = parse_localized_decimal(_get_mapped(row, mapping, "unit_cost_minor"))
        if cost_minor_dec is None:
            cost_major = parse_localized_decimal(_get_mapped(row, mapping, "unit_cost"))
            if cost_major is not None:
                cost_minor_dec = (cost_major * Decimal("100")).quantize(Decimal("1"))
        unit_cost_minor = int(cost_minor_dec) if cost_minor_dec is not None else None
        if unit_cost_minor is not None and unit_cost_minor < 0:
            raise AppError(422, "VALIDATION_ERROR", "unit_cost_minor must be >= 0.")

        selling_dec = parse_localized_decimal(_get_mapped(row, mapping, "selling_price_minor"))
        selling_minor = int(selling_dec) if selling_dec is not None else None
        conv = parse_localized_decimal(_get_mapped(row, mapping, "unit_conversion_factor")) or Decimal("1")
        moq = parse_localized_decimal(_get_mapped(row, mapping, "moq_units")) or Decimal("1")
        pack = parse_localized_decimal(_get_mapped(row, mapping, "pack_size_units")) or Decimal("1")
        lt_dec = parse_localized_decimal(_get_mapped(row, mapping, "lead_time_days"))
        mov_dec = parse_localized_decimal(_get_mapped(row, mapping, "min_order_value_minor"))
        landed_dec = parse_localized_decimal(_get_mapped(row, mapping, "landed_charge_minor"))

        return (
            {
                "sku": str(sku),
                "product_name": str(_get_mapped(row, mapping, "product_name") or sku),
                "category": str(_get_mapped(row, mapping, "category") or "General"),
                "base_unit": str(_get_mapped(row, mapping, "base_unit") or org.default_unit),
                "status": str(_get_mapped(row, mapping, "status") or "active").lower(),
                "currency": currency,
                "selling_price_minor": selling_minor,
                "supplier_code": (
                    str(_get_mapped(row, mapping, "supplier_code"))
                    if _get_mapped(row, mapping, "supplier_code")
                    else None
                ),
                "supplier_name": (
                    str(_get_mapped(row, mapping, "supplier_name"))
                    if _get_mapped(row, mapping, "supplier_name")
                    else None
                ),
                "lead_time_days": int(lt_dec) if lt_dec is not None else 7,
                "purchase_unit": str(
                    _get_mapped(row, mapping, "purchase_unit")
                    or _get_mapped(row, mapping, "base_unit")
                    or org.default_unit
                ),
                "unit_conversion_factor": str(conv),
                "moq_units": str(moq),
                "pack_size_units": str(pack),
                "unit_cost_minor": unit_cost_minor,
                "min_order_value_minor": int(mov_dec) if mov_dec is not None else 0,
                "landed_charge_minor": int(landed_dec) if landed_dec is not None else 0,
            },
            f"{sku}|{_get_mapped(row, mapping, 'supplier_code') or ''}",
            False,
        )

    if dataset_type == "open_pos":
        po_number = _get_mapped(row, mapping, "po_number")
        po_line_ref = str(_get_mapped(row, mapping, "po_line_ref") or "1")
        supplier_code = _get_mapped(row, mapping, "supplier_code")
        loc_code = _get_mapped(row, mapping, "location_code") or "MAIN-WH"
        sku = _get_mapped(row, mapping, "sku")
        order_date = parse_date_value(_get_mapped(row, mapping, "order_date"), preference=date_pref)
        eta_date = parse_date_value(
            _get_mapped(row, mapping, "expected_arrival_date"), preference=date_pref
        )
        ordered_qty = parse_localized_decimal(_get_mapped(row, mapping, "ordered_qty"))
        if not po_number or not supplier_code or not sku or order_date is None or eta_date is None:
            raise AppError(422, "VALIDATION_ERROR", "Missing required PO line fields.")
        if ordered_qty is None or ordered_qty < 0:
            raise AppError(422, "VALIDATION_ERROR", "ordered_qty must be provided and >= 0.")

        currency = (_get_mapped(row, mapping, "currency") or org.currency).upper()
        if currency != org.currency:
            raise AppError(
                422,
                "CURRENCY_MISMATCH",
                f"Currency '{currency}' does not match workspace currency '{org.currency}'.",
            )
        received = parse_localized_decimal(_get_mapped(row, mapping, "received_qty")) or Decimal("0")
        cancelled = parse_localized_decimal(_get_mapped(row, mapping, "cancelled_qty")) or Decimal("0")
        in_stock = parse_localized_decimal(_get_mapped(row, mapping, "already_in_stock_qty")) or Decimal("0")
        conv = parse_localized_decimal(_get_mapped(row, mapping, "unit_conversion_factor")) or Decimal("1")
        cost_dec = parse_localized_decimal(_get_mapped(row, mapping, "unit_cost_minor"))

        is_dup = (str(po_number), po_line_ref) in existing_po_lines
        return (
            {
                "po_number": str(po_number),
                "po_line_ref": po_line_ref,
                "supplier_code": str(supplier_code),
                "location_code": str(loc_code),
                "sku": str(sku),
                "order_date": order_date.isoformat(),
                "expected_arrival_date": eta_date.isoformat(),
                "ordered_qty": str(ordered_qty),
                "received_qty": str(received),
                "cancelled_qty": str(cancelled),
                "already_in_stock_qty": str(in_stock),
                "unit": str(_get_mapped(row, mapping, "unit") or org.default_unit),
                "unit_conversion_factor": str(conv),
                "unit_cost_minor": int(cost_dec) if cost_dec is not None else None,
                "currency": currency,
                "confirmed": parse_bool_flag(_get_mapped(row, mapping, "confirmed"), True),
            },
            f"{po_number}|{po_line_ref}",
            is_dup,
        )

    # promotions
    sku = _get_mapped(row, mapping, "sku")
    loc = _get_mapped(row, mapping, "location_code") or "MAIN-WH"
    promo_date = parse_date_value(_get_mapped(row, mapping, "promo_date"), preference=date_pref)
    uplift = parse_localized_decimal(_get_mapped(row, mapping, "promo_uplift_pct"))
    if not sku or promo_date is None or uplift is None:
        raise AppError(422, "VALIDATION_ERROR", "Missing required promotion fields.")
    return (
        {
            "sku": str(sku),
            "location_code": str(loc),
            "promo_date": promo_date.isoformat(),
            "promo_uplift_pct": str(uplift),
        },
        f"{sku}|{loc}|{promo_date.isoformat()}",
        False,
    )


def preview_import_batch(
    db: Session,
    *,
    org: Organisation,
    batch_id: uuid.UUID,
    column_mapping: dict[str, str] | None = None,
    date_format_preference: str | None = None,
    sheet_name: str | None = None,
) -> tuple[ImportBatch, EvaluatedBatch]:
    """Validate rows, persist row issues, and return dry-run preview stats."""
    batch = _get_batch_for_org(db, org.id, batch_id)
    mapping = column_mapping or batch.column_mapping_json
    if sheet_name:
        batch.selected_sheet = sheet_name
    if date_format_preference:
        if date_format_preference not in {"DMY", "MDY", "ISO"}:
            raise AppError(422, "VALIDATION_ERROR", "date_format_preference must be DMY or MDY.")
        batch.date_format_preference = date_format_preference
    batch.column_mapping_json = mapping

    evaluated = _evaluate_batch_rows(
        db,
        org=org,
        batch=batch,
        mapping=mapping,
        date_format_preference=batch.date_format_preference,
        sheet_name=batch.selected_sheet,
    )

    db.execute(delete(ImportRowIssue).where(ImportRowIssue.batch_id == batch.id))
    for issue in evaluated.issues:
        db.add(
            ImportRowIssue(
                org_id=org.id,
                batch_id=batch.id,
                row_number=issue["row_number"],
                severity=issue["severity"],
                code=issue["code"],
                field_name=issue["field_name"],
                message=issue["message"],
                raw_row_json=issue["raw_row"],
            )
        )

    batch.total_rows = evaluated.total_rows
    batch.accepted_rows = len(evaluated.accepted_rows)
    batch.rejected_rows = len(evaluated.issues)
    batch.duplicate_rows = evaluated.duplicate_rows
    batch.proposed_changes_json = evaluated.proposed_changes
    batch.status = "previewed"
    db.commit()
    db.refresh(batch)
    return batch, evaluated


def commit_import_batch(
    db: Session,
    *,
    org: Organisation,
    actor: Profile,
    batch_id: uuid.UUID,
    idempotency_key: str,
) -> tuple[ImportBatch, AsyncJob]:
    """Commit validated rows atomically in a DB transaction with idempotency protection."""
    batch = _get_batch_for_org(db, org.id, batch_id)
    if batch.commit_idempotency_key == idempotency_key and batch.status == "committed":
        existing_job = db.scalar(
            select(AsyncJob).where(
                AsyncJob.org_id == org.id,
                AsyncJob.job_type == "import_commit",
                AsyncJob.idempotency_key == idempotency_key,
            )
        )
        if existing_job is not None:
            return batch, existing_job

    existing_same_key = db.scalar(
        select(ImportBatch).where(
            ImportBatch.org_id == org.id,
            ImportBatch.commit_idempotency_key == idempotency_key,
            ImportBatch.id != batch.id,
        )
    )
    if existing_same_key is not None:
        raise AppError(
            409,
            "CONFLICT_IDEMPOTENCY",
            "idempotency_key was already used by a different import batch.",
        )

    if batch.status == "reversed":
        raise AppError(409, "CONFLICT_IDEMPOTENCY", "Reversed batch cannot be re-committed.")

    evaluated = _evaluate_batch_rows(
        db,
        org=org,
        batch=batch,
        mapping=batch.column_mapping_json,
        date_format_preference=batch.date_format_preference,
        sheet_name=batch.selected_sheet,
    )

    job = db.scalar(
        select(AsyncJob).where(
            AsyncJob.org_id == org.id,
            AsyncJob.job_type == "import_commit",
            AsyncJob.idempotency_key == idempotency_key,
        )
    )
    if job is None:
        job = AsyncJob(
            org_id=org.id,
            job_type="import_commit",
            status="running",
            idempotency_key=idempotency_key,
            total_items=len(evaluated.accepted_rows),
            cursor_offset=0,
            progress_pct=0,
            payload_json={"batch_id": str(batch.id)},
            created_by_user_id=actor.id,
            started_at=utcnow(),
        )
        db.add(job)
        db.flush()

    committed_count = _apply_accepted_rows(
        db, org=org, batch=batch, actor=actor, rows=evaluated.accepted_rows
    )

    batch.commit_idempotency_key = idempotency_key
    batch.committed_rows = committed_count
    batch.accepted_rows = len(evaluated.accepted_rows)
    batch.rejected_rows = len(evaluated.issues)
    batch.duplicate_rows = evaluated.duplicate_rows
    batch.status = "committed"
    batch.committed_at = utcnow()

    job.cursor_offset = len(evaluated.accepted_rows)
    job.progress_pct = 100
    job.status = "completed"
    job.completed_at = utcnow()
    job.result_json = {"batch_id": str(batch.id), "committed_rows": committed_count}

    if batch.dataset_type in {"stock_snapshot", "open_pos", "sales_history"} and committed_count > 0:
        mark_active_plans_stale(
            db,
            org_id=org.id,
            actor_user_id=actor.id,
            actor_label=actor.email,
            reason=f"Import batch {batch.filename} ({batch.dataset_type}) committed.",
        )

    record_audit_event(
        db,
        org_id=org.id,
        actor_user_id=actor.id,
        actor_label=actor.email,
        action="import_committed",
        resource_type="import_batch",
        resource_id=str(batch.id),
        details={
            "committed_rows": committed_count,
            "duplicate_rows": evaluated.duplicate_rows,
            "rejected_rows": len(evaluated.issues),
        },
    )
    db.commit()
    db.refresh(batch)
    db.refresh(job)
    return batch, job


def _get_or_create_product(
    db: Session, org: Organisation, sku: str, name: str | None = None, base_unit: str | None = None
) -> Product:
    prod = db.scalar(select(Product).where(Product.org_id == org.id, Product.sku == sku))
    if prod is None:
        prod = Product(
            org_id=org.id,
            sku=sku,
            name=name or sku,
            base_unit=base_unit or org.default_unit,
            currency=org.currency,
        )
        db.add(prod)
        db.flush()
    return prod


def _get_or_create_location(db: Session, org: Organisation, code: str) -> Location:
    loc = db.scalar(select(Location).where(Location.org_id == org.id, Location.code == code))
    if loc is None:
        loc = Location(org_id=org.id, code=code, name=code, timezone=org.timezone)
        db.add(loc)
        db.flush()
    return loc


def _get_or_create_supplier(
    db: Session, org: Organisation, code: str, name: str | None = None
) -> Supplier:
    sup = db.scalar(select(Supplier).where(Supplier.org_id == org.id, Supplier.code == code))
    if sup is None:
        sup = Supplier(
            org_id=org.id,
            code=code,
            name=name or code,
            currency=org.currency,
        )
        db.add(sup)
        db.flush()
    return sup


def _flush_in_fk_order(db: Session, objects: list[Any]) -> None:
    """Flush batched ORM inserts in parent-to-child FK tiers to minimize roundtrips."""
    if not objects:
        return
    tier1_types = (Product, Location, Supplier)
    tier2_types = (SupplierProduct, Order, PurchaseOrder, StockSnapshot, StockPolicy)
    tier1 = [o for o in objects if isinstance(o, tier1_types)]
    tier2 = [o for o in objects if isinstance(o, tier2_types)]
    tier3 = [o for o in objects if not isinstance(o, (*tier1_types, *tier2_types))]
    for tier in (tier1, tier2, tier3):
        if tier:
            db.add_all(tier)
            db.flush()


def _apply_accepted_rows(
    db: Session,
    *,
    org: Organisation,
    batch: ImportBatch,
    actor: Profile,
    rows: list[dict[str, Any]],
) -> int:
    # Preload org lookup tables once to avoid N+1 SQL roundtrips over remote Postgres
    prod_cache: dict[str, Product] = {
        p.sku: p for p in db.scalars(select(Product).where(Product.org_id == org.id)).all()
    }
    loc_cache: dict[str, Location] = {
        loc.code: loc for loc in db.scalars(select(Location).where(Location.org_id == org.id)).all()
    }
    sup_cache: dict[str, Supplier] = {
        s.code: s for s in db.scalars(select(Supplier).where(Supplier.org_id == org.id)).all()
    }
    new_objects: list[Any] = []

    def _cached_product(
        sku: str, name: str | None = None, base_unit: str | None = None
    ) -> Product:
        prod = prod_cache.get(sku)
        if prod is None:
            prod = Product(
                id=uuid.uuid4(),
                org_id=org.id,
                sku=sku,
                name=name or sku,
                base_unit=base_unit or org.default_unit,
                currency=org.currency,
            )
            prod_cache[sku] = prod
            new_objects.append(prod)
        return prod

    def _cached_location(code: str) -> Location:
        loc = loc_cache.get(code)
        if loc is None:
            loc = Location(
                id=uuid.uuid4(),
                org_id=org.id,
                code=code,
                name=code,
                timezone=org.timezone,
            )
            loc_cache[code] = loc
            new_objects.append(loc)
        return loc

    def _cached_supplier(code: str, name: str | None = None) -> Supplier:
        sup = sup_cache.get(code)
        if sup is None:
            sup = Supplier(
                id=uuid.uuid4(),
                org_id=org.id,
                code=code,
                name=name or code,
                currency=org.currency,
            )
            sup_cache[code] = sup
            new_objects.append(sup)
        return sup

    committed = 0
    if batch.dataset_type == "products_suppliers":
        sp_cache: dict[tuple[uuid.UUID, uuid.UUID], SupplierProduct] = {
            (sp.supplier_id, sp.product_id): sp
            for sp in db.scalars(
                select(SupplierProduct).where(SupplierProduct.org_id == org.id)
            ).all()
        }
        for r in rows:
            prod = prod_cache.get(r["sku"])
            if prod is None:
                prod = Product(
                    id=uuid.uuid4(),
                    org_id=org.id,
                    sku=r["sku"],
                    name=r["product_name"],
                    category=r["category"],
                    base_unit=r["base_unit"],
                    status=r["status"],
                    currency=r["currency"],
                    selling_price_minor=r["selling_price_minor"],
                )
                prod_cache[r["sku"]] = prod
                new_objects.append(prod)
            else:
                prod.name = r["product_name"]
                prod.category = r["category"]
                prod.base_unit = r["base_unit"]
                prod.status = r["status"]
                if r["selling_price_minor"] is not None:
                    prod.selling_price_minor = r["selling_price_minor"]

            if r["supplier_code"]:
                sup = _cached_supplier(r["supplier_code"], name=r["supplier_name"])
                sup.lead_time_days = r["lead_time_days"]
                sup.min_order_value_minor = r["min_order_value_minor"]
                sup.landed_charge_minor = r["landed_charge_minor"]
                if r["supplier_name"]:
                    sup.name = r["supplier_name"]

                sp_key = (sup.id, prod.id)
                sp = sp_cache.get(sp_key)
                if sp is None:
                    history = (
                        [
                            {
                                "unit_cost_minor": r["unit_cost_minor"],
                                "recorded_at": utcnow().isoformat(),
                            }
                        ]
                        if r["unit_cost_minor"] is not None
                        else []
                    )
                    sp = SupplierProduct(
                        id=uuid.uuid4(),
                        org_id=org.id,
                        supplier_id=sup.id,
                        product_id=prod.id,
                        purchase_unit=r["purchase_unit"],
                        unit_conversion_factor=Decimal(r["unit_conversion_factor"]),
                        moq_units=Decimal(r["moq_units"]),
                        pack_size_units=Decimal(r["pack_size_units"]),
                        unit_cost_minor=r["unit_cost_minor"],
                        currency=r["currency"],
                        cost_history_json=history,
                    )
                    sp_cache[sp_key] = sp
                    new_objects.append(sp)
                else:
                    sp.purchase_unit = r["purchase_unit"]
                    sp.unit_conversion_factor = Decimal(r["unit_conversion_factor"])
                    sp.moq_units = Decimal(r["moq_units"])
                    sp.pack_size_units = Decimal(r["pack_size_units"])
                    if r["unit_cost_minor"] is not None:
                        if sp.unit_cost_minor != r["unit_cost_minor"]:
                            sp.cost_history_json = [
                                *sp.cost_history_json,
                                {
                                    "unit_cost_minor": r["unit_cost_minor"],
                                    "recorded_at": utcnow().isoformat(),
                                },
                            ]
                        sp.unit_cost_minor = r["unit_cost_minor"]
            committed += 1
        _flush_in_fk_order(db, new_objects)
        return committed

    if batch.dataset_type == "sales_history":
        order_cache: dict[str, Order] = {
            o.external_order_id: o
            for o in db.scalars(select(Order).where(Order.org_id == org.id)).all()
        }
        existing_line_ids: set[str] = set(
            db.scalars(
                select(OrderLine.external_line_id).where(OrderLine.org_id == org.id)
            ).all()
        )
        existing_return_ids: set[str] = set(
            db.scalars(
                select(Return.external_return_id).where(Return.org_id == org.id)
            ).all()
        )
        for r in rows:
            if r["external_line_id"] in existing_line_ids:
                continue
            prod = _cached_product(r["sku"], base_unit=r["unit"])
            loc = _cached_location(r["location_code"])
            ext_oid = r["external_order_id"]
            sale_d = parse_date_value(r["sale_date"])
            assert sale_d is not None
            order = order_cache.get(ext_oid)
            if order is None:
                order = Order(
                    id=uuid.uuid4(),
                    org_id=org.id,
                    external_order_id=ext_oid,
                    order_number=ext_oid,
                    source="csv",
                    import_batch_id=batch.id,
                    sale_date=sale_d,
                    currency=r["currency"],
                    status="cancelled" if r["status"] == "cancelled" else "completed",
                )
                order_cache[ext_oid] = order
                new_objects.append(order)

            existing_line_ids.add(r["external_line_id"])
            new_objects.append(
                OrderLine(
                    id=uuid.uuid4(),
                    org_id=org.id,
                    order_id=order.id,
                    product_id=prod.id,
                    location_id=loc.id,
                    import_batch_id=batch.id,
                    external_line_id=r["external_line_id"],
                    sale_date=sale_d,
                    quantity=Decimal(r["quantity"]),
                    unit=r["unit"],
                    unit_price_minor=r["unit_price_minor"],
                    currency=r["currency"],
                    status=r["status"],
                    is_promo=r["is_promo"],
                    stockout_censored=r["stockout_censored"],
                )
            )
            if r["status"] == "returned":
                ret_id = f"ret:{r['external_line_id']}"
                if ret_id not in existing_return_ids:
                    existing_return_ids.add(ret_id)
                    new_objects.append(
                        Return(
                            id=uuid.uuid4(),
                            org_id=org.id,
                            product_id=prod.id,
                            location_id=loc.id,
                            import_batch_id=batch.id,
                            external_return_id=ret_id,
                            return_date=sale_d,
                            quantity=Decimal(r["quantity"]),
                            unit=r["unit"],
                        )
                    )
            committed += 1
        _flush_in_fk_order(db, new_objects)
        return committed

    if batch.dataset_type == "stock_snapshot":
        existing_snaps: set[tuple[uuid.UUID, uuid.UUID, datetime]] = {
            (pid, lid, ts.replace(tzinfo=None))
            for pid, lid, ts in db.execute(
                select(
                    StockSnapshot.product_id,
                    StockSnapshot.location_id,
                    StockSnapshot.as_of_at,
                ).where(StockSnapshot.org_id == org.id)
            ).all()
        }
        for r in rows:
            prod = _cached_product(r["sku"], base_unit=r["unit"])
            loc = _cached_location(r["location_code"])
            ts = parse_datetime_utc(r["as_of_at"])
            assert ts is not None
            snap_key = (prod.id, loc.id, ts.replace(tzinfo=None))
            if snap_key in existing_snaps:
                continue
            existing_snaps.add(snap_key)
            new_objects.append(
                StockSnapshot(
                    id=uuid.uuid4(),
                    org_id=org.id,
                    product_id=prod.id,
                    location_id=loc.id,
                    import_batch_id=batch.id,
                    source_ref=batch.filename,
                    as_of_at=ts,
                    as_of_date=ts.date(),
                    physical_on_hand=Decimal(r["physical_on_hand"]),
                    reserved_units=Decimal(r["reserved_units"]),
                    unavailable_units=Decimal(r["unavailable_units"]),
                    unit=r["unit"],
                )
            )
            committed += 1
        _flush_in_fk_order(db, new_objects)
        return committed

    if batch.dataset_type == "open_pos":
        po_cache: dict[str, PurchaseOrder] = {
            po.po_number: po
            for po in db.scalars(
                select(PurchaseOrder).where(PurchaseOrder.org_id == org.id)
            ).all()
        }
        existing_pol_keys: set[tuple[uuid.UUID, str]] = {
            (po_id, ref)
            for po_id, ref in db.execute(
                select(POLine.purchase_order_id, POLine.po_line_ref).where(
                    POLine.org_id == org.id
                )
            ).all()
        }
        for r in rows:
            sup = _cached_supplier(r["supplier_code"])
            loc = _cached_location(r["location_code"])
            prod = _cached_product(r["sku"])
            po = po_cache.get(r["po_number"])
            if po is None:
                ord_d = parse_date_value(r["order_date"])
                eta_d = parse_date_value(r["expected_arrival_date"])
                assert ord_d and eta_d
                po = PurchaseOrder(
                    id=uuid.uuid4(),
                    org_id=org.id,
                    supplier_id=sup.id,
                    location_id=loc.id,
                    import_batch_id=batch.id,
                    po_number=r["po_number"],
                    currency=r["currency"],
                    order_date=ord_d,
                    expected_arrival_date=eta_d,
                    status="confirmed" if r["confirmed"] else "draft",
                )
                po_cache[r["po_number"]] = po
                new_objects.append(po)

            pol_key = (po.id, r["po_line_ref"])
            if pol_key in existing_pol_keys:
                continue
            existing_pol_keys.add(pol_key)
            eta_d = parse_date_value(r["expected_arrival_date"])
            assert eta_d is not None
            new_objects.append(
                POLine(
                    id=uuid.uuid4(),
                    org_id=org.id,
                    purchase_order_id=po.id,
                    product_id=prod.id,
                    import_batch_id=batch.id,
                    po_line_ref=r["po_line_ref"],
                    ordered_qty=Decimal(r["ordered_qty"]),
                    received_qty=Decimal(r["received_qty"]),
                    cancelled_qty=Decimal(r["cancelled_qty"]),
                    already_in_stock_qty=Decimal(r["already_in_stock_qty"]),
                    unit=r["unit"],
                    unit_conversion_factor=Decimal(r["unit_conversion_factor"]),
                    unit_cost_minor=r["unit_cost_minor"],
                    expected_arrival_date=eta_d,
                    is_confirmed=r["confirmed"],
                )
            )
            committed += 1
        _flush_in_fk_order(db, new_objects)
        return committed

    # promotions
    pol_cache: dict[tuple[uuid.UUID, uuid.UUID], StockPolicy] = {
        (p.product_id, p.location_id): p
        for p in db.scalars(select(StockPolicy).where(StockPolicy.org_id == org.id)).all()
    }
    for r in rows:
        prod = _cached_product(r["sku"])
        loc = _cached_location(r["location_code"])
        key = (prod.id, loc.id)
        pol = pol_cache.get(key)
        if pol is None:
            pol = StockPolicy(
                id=uuid.uuid4(),
                org_id=org.id,
                product_id=prod.id,
                location_id=loc.id,
                promo_dates_json=[r["promo_date"]],
                promo_uplift_pct=Decimal(r["promo_uplift_pct"]),
            )
            pol_cache[key] = pol
            new_objects.append(pol)
        else:
            dates_set = sorted({*pol.promo_dates_json, r["promo_date"]})
            pol.promo_dates_json = dates_set
            pol.promo_uplift_pct = Decimal(r["promo_uplift_pct"])
        committed += 1
    _flush_in_fk_order(db, new_objects)
    return committed


def generate_rejected_csv(db: Session, *, org: Organisation, batch_id: uuid.UUID) -> tuple[bytes, str]:
    """Export rejected rows for a batch with spreadsheet formula neutralization."""
    batch = _get_batch_for_org(db, org.id, batch_id)
    issues = list(
        db.scalars(
            select(ImportRowIssue)
            .where(ImportRowIssue.batch_id == batch.id, ImportRowIssue.org_id == org.id)
            .order_by(ImportRowIssue.row_number.asc())
        ).all()
    )
    all_keys: list[str] = []
    seen_keys: set[str] = set()
    for iss in issues:
        for k in iss.raw_row_json:
            if k not in seen_keys:
                seen_keys.add(k)
                all_keys.append(k)

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["row_number", "error_code", "error_message", *all_keys])
    for iss in issues:
        row_cells = [
            iss.row_number,
            neutralize_formula_cell(iss.code),
            neutralize_formula_cell(iss.message),
            *[
                neutralize_formula_cell(
                    str(iss.raw_row_json[k]) if iss.raw_row_json.get(k) is not None else ""
                )
                for k in all_keys
            ],
        ]
        writer.writerow(row_cells)

    return buf.getvalue().encode("utf-8"), f"rejected_{batch.id}.csv"


def reverse_import_batch(
    db: Session,
    *,
    org: Organisation,
    actor: Profile,
    batch_id: uuid.UUID,
) -> ImportBatch:
    """Atomically reverse rows committed by a batch and mark active plans stale."""
    batch = _get_batch_for_org(db, org.id, batch_id)
    if batch.status == "reversed":
        return batch
    if batch.status != "committed":
        raise AppError(409, "CONFLICT_IDEMPOTENCY", "Only committed batches can be reversed.")

    affected_operational_data = False

    # Delete committed rows scoped strictly to this import_batch_id
    res_ret = db.execute(
        delete(Return).where(Return.org_id == org.id, Return.import_batch_id == batch.id)
    )
    res_ol = db.execute(
        delete(OrderLine).where(OrderLine.org_id == org.id, OrderLine.import_batch_id == batch.id)
    )
    res_ord = db.execute(
        delete(Order).where(
            Order.org_id == org.id,
            Order.import_batch_id == batch.id,
            ~select(OrderLine.id).where(OrderLine.order_id == Order.id).exists(),
        )
    )
    res_snap = db.execute(
        delete(StockSnapshot).where(
            StockSnapshot.org_id == org.id, StockSnapshot.import_batch_id == batch.id
        )
    )
    res_pol = db.execute(
        delete(POLine).where(POLine.org_id == org.id, POLine.import_batch_id == batch.id)
    )
    res_po = db.execute(
        delete(PurchaseOrder).where(
            PurchaseOrder.org_id == org.id,
            PurchaseOrder.import_batch_id == batch.id,
            ~select(POLine.id).where(POLine.purchase_order_id == PurchaseOrder.id).exists(),
        )
    )

    if any(
        (r.rowcount or 0) > 0
        for r in (res_ret, res_ol, res_ord, res_snap, res_pol, res_po)
    ):
        affected_operational_data = True

    batch.status = "reversed"
    batch.reversed_at = utcnow()

    if affected_operational_data:
        mark_active_plans_stale(
            db,
            org_id=org.id,
            actor_user_id=actor.id,
            actor_label=actor.email,
            reason=f"Import batch {batch.filename} was reversed.",
        )

    first_prod_id = db.scalar(select(Product.id).where(Product.org_id == org.id))
    first_loc_id = db.scalar(select(Location.id).where(Location.org_id == org.id))
    if first_prod_id and first_loc_id:
        db.add(
            InventoryMovement(
                org_id=org.id,
                product_id=first_prod_id,
                location_id=first_loc_id,
                movement_type="reversal",
                quantity_delta=Decimal("0"),
                reference_type="import_batch",
                reference_id=str(batch.id),
                occurred_at=utcnow(),
            )
        )

    record_audit_event(
        db,
        org_id=org.id,
        actor_user_id=actor.id,
        actor_label=actor.email,
        action="import_reversed",
        resource_type="import_batch",
        resource_id=str(batch.id),
        details={"affected_operational_data": affected_operational_data},
    )
    db.commit()
    db.refresh(batch)
    return batch
