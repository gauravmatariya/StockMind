"""Downloadable CSV and XLSX ingestion templates for all StockMind dataset types."""

from __future__ import annotations

import csv
import io
from typing import Literal

import openpyxl

from app.core.errors import AppError

DatasetType = Literal[
    "sales_history",
    "stock_snapshot",
    "products_suppliers",
    "open_pos",
    "promotions",
]

TEMPLATE_SPECS: dict[str, dict[str, list[list[str]]]] = {
    "sales_history": {
        "headers": [
            [
                "external_line_id",
                "external_order_id",
                "sale_date",
                "sku",
                "location_code",
                "quantity",
                "unit",
                "unit_price_minor",
                "currency",
                "status",
                "is_promo",
                "stockout_censored",
            ]
        ],
        "examples": [
            [
                "ORD-1001-L1",
                "ORD-1001",
                "2026-12-15",
                "00123",
                "BLR-WH1",
                "12",
                "pack",
                "24000",
                "INR",
                "sold",
                "false",
                "false",
            ]
        ],
    },
    "stock_snapshot": {
        "headers": [
            [
                "sku",
                "location_code",
                "as_of_at",
                "physical_on_hand",
                "reserved_units",
                "unavailable_units",
                "unit",
            ]
        ],
        "examples": [
            ["00123", "BLR-WH1", "2026-12-21T02:00:00Z", "60", "12", "6", "pack"]
        ],
    },
    "products_suppliers": {
        "headers": [
            [
                "sku",
                "product_name",
                "category",
                "base_unit",
                "status",
                "currency",
                "selling_price_minor",
                "supplier_code",
                "supplier_name",
                "lead_time_days",
                "purchase_unit",
                "unit_conversion_factor",
                "moq_units",
                "pack_size_units",
                "unit_cost_minor",
                "min_order_value_minor",
                "landed_charge_minor",
            ]
        ],
        "examples": [
            [
                "00123",
                "Assam Gold CTC Tea 250g",
                "Beverages",
                "pack",
                "active",
                "INR",
                "24000",
                "SUP-NILGIRI",
                "Nilgiri Tea Co.",
                "7",
                "pack",
                "1",
                "24",
                "12",
                "15000",
                "500000",
                "25000",
            ]
        ],
    },
    "open_pos": {
        "headers": [
            [
                "po_number",
                "po_line_ref",
                "supplier_code",
                "location_code",
                "sku",
                "order_date",
                "expected_arrival_date",
                "ordered_qty",
                "received_qty",
                "cancelled_qty",
                "already_in_stock_qty",
                "unit",
                "unit_conversion_factor",
                "unit_cost_minor",
                "currency",
                "confirmed",
            ]
        ],
        "examples": [
            [
                "PO-2026-0041",
                "1",
                "SUP-NILGIRI",
                "BLR-WH1",
                "00123",
                "2026-12-16",
                "2026-12-26",
                "60",
                "25",
                "5",
                "0",
                "pack",
                "1",
                "15000",
                "INR",
                "true",
            ]
        ],
    },
    "promotions": {
        "headers": [["sku", "location_code", "promo_date", "promo_uplift_pct"]],
        "examples": [["00123", "BLR-WH1", "2026-12-28", "25"]],
    },
}


def build_template_bytes(dataset_type: str, fmt: str) -> tuple[bytes, str, str]:
    """Generate CSV or XLSX template bytes, filename, and content type."""
    if dataset_type not in TEMPLATE_SPECS:
        raise AppError(422, "VALIDATION_ERROR", f"Unsupported dataset_type '{dataset_type}'.")
    fmt_clean = fmt.lower().strip()
    if fmt_clean not in {"csv", "xlsx"}:
        raise AppError(422, "VALIDATION_ERROR", f"Unsupported template format '{fmt}'.")

    spec = TEMPLATE_SPECS[dataset_type]
    headers = spec["headers"][0]
    examples = spec["examples"]

    if fmt_clean == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(headers)
        for row in examples:
            writer.writerow(row)
        return (
            buf.getvalue().encode("utf-8"),
            f"stockmind_template_{dataset_type}.csv",
            "text/csv; charset=utf-8",
        )

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = dataset_type
    ws.append(headers)
    for row in examples:
        ws.append(row)
    # Keep all template cells formatted as explicit text so Excel preserves leading zeros
    for row_cells in ws.iter_rows(min_row=1, max_row=len(examples) + 1):
        for cell in row_cells:
            cell.number_format = "@"

    out = io.BytesIO()
    wb.save(out)
    return (
        out.getvalue(),
        f"stockmind_template_{dataset_type}.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
