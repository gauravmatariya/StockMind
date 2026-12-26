"""Plan & report export generators (CSV, XLSX, PDF) with formula injection defense."""

from __future__ import annotations

import csv
import io
from decimal import Decimal
from typing import Any
from xml.sax.saxutils import escape as xml_escape

import openpyxl
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.errors import AppError
from app.core.security import neutralize_formula_cell


def _to_numeric(val: Any) -> int | float | None:
    if val is None or val == "":
        return None
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    if isinstance(val, float):
        return val
    if isinstance(val, Decimal):
        return int(val) if val == val.to_integral_value() else float(val)
    d = Decimal(str(val))
    return int(d) if d == d.to_integral_value() else float(d)


def _format_minor(minor: int | None, currency: str) -> str:
    if minor is None:
        return "N/A"
    major = Decimal(minor) / Decimal("100")
    return f"{currency} {major:,.2f}"


def generate_plan_export_bytes(
    *,
    export_type: str,
    plan_payload: dict[str, Any],
    workspace_name: str,
) -> tuple[bytes, str, str]:
    """Render a plan/purchase-draft export as CSV, XLSX, or PDF."""
    fmt = export_type.lower().strip()
    if fmt not in {"csv", "xlsx", "pdf"}:
        raise AppError(422, "VALIDATION_ERROR", f"Unsupported export_type '{export_type}'.")

    plan_name = str(plan_payload.get("name") or "purchase_plan")
    safe_slug = "".join(c if c.isalnum() or c in "-_" else "_" for c in plan_name)[:60]
    currency = str(plan_payload.get("currency") or "INR")
    lines = plan_payload.get("lines") or []

    headers = [
        "sku",
        "product_name",
        "location_code",
        "supplier_code",
        "supplier_name",
        "available_stock",
        "eligible_inbound",
        "recommended_order_qty",
        "override_qty",
        "override_reason",
        "pack_size",
        "moq",
        "unit_cost_minor",
        "line_cost_minor",
        "status_flag",
    ]

    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(headers)
        for line in lines:
            writer.writerow(
                [
                    neutralize_formula_cell(str(line.get("sku") or "")),
                    neutralize_formula_cell(str(line.get("product_name") or "")),
                    neutralize_formula_cell(str(line.get("location_code") or "")),
                    neutralize_formula_cell(str(line.get("supplier_code") or "")),
                    neutralize_formula_cell(str(line.get("supplier_name") or "")),
                    _to_numeric(line.get("available_stock")) or 0,
                    _to_numeric(line.get("eligible_inbound")) or 0,
                    _to_numeric(line.get("recommended_order_qty")) or 0,
                    _to_numeric(line.get("override_qty")) if line.get("override_qty") is not None else "",
                    neutralize_formula_cell(str(line.get("override_reason") or "")),
                    _to_numeric(line.get("pack_size")) or 1,
                    _to_numeric(line.get("moq")) or 1,
                    _to_numeric(line.get("unit_cost_minor")) if line.get("unit_cost_minor") is not None else "",
                    _to_numeric(line.get("line_cost_minor")) or 0,
                    neutralize_formula_cell(str(line.get("status_flag") or "")),
                ]
            )
        return (
            buf.getvalue().encode("utf-8"),
            f"stockmind_{safe_slug}.csv",
            "text/csv; charset=utf-8",
        )

    if fmt == "xlsx":
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Purchase Draft"
        ws.append(headers)
        for line in lines:
            row = [
                neutralize_formula_cell(str(line.get("sku") or "")),
                neutralize_formula_cell(str(line.get("product_name") or "")),
                neutralize_formula_cell(str(line.get("location_code") or "")),
                neutralize_formula_cell(str(line.get("supplier_code") or "")),
                neutralize_formula_cell(str(line.get("supplier_name") or "")),
                _to_numeric(line.get("available_stock")) or 0,
                _to_numeric(line.get("eligible_inbound")) or 0,
                _to_numeric(line.get("recommended_order_qty")) or 0,
                _to_numeric(line.get("override_qty")),
                neutralize_formula_cell(str(line.get("override_reason") or "")),
                _to_numeric(line.get("pack_size")) or 1,
                _to_numeric(line.get("moq")) or 1,
                _to_numeric(line.get("unit_cost_minor")),
                _to_numeric(line.get("line_cost_minor")) or 0,
                neutralize_formula_cell(str(line.get("status_flag") or "")),
            ]
            ws.append(row)

        summary = wb.create_sheet("Summary")
        totals = plan_payload.get("totals") or {}
        summary.append(["Workspace", neutralize_formula_cell(workspace_name)])
        summary.append(["Plan Name", neutralize_formula_cell(plan_name)])
        summary.append(["Status", neutralize_formula_cell(str(plan_payload.get("status") or ""))])
        summary.append(["Currency", neutralize_formula_cell(currency)])
        summary.append(["Solver", neutralize_formula_cell(str(plan_payload.get("solver_used") or ""))])
        summary.append(["Funded Cost (minor)", _to_numeric(totals.get("funded_cost_minor")) or 0])
        summary.append(["Budget (minor)", _to_numeric(plan_payload.get("budget_minor"))])

        out = io.BytesIO()
        wb.save(out)
        return (
            out.getvalue(),
            f"stockmind_{safe_slug}.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    # PDF via ReportLab
    buf_pdf = io.BytesIO()
    doc = SimpleDocTemplate(buf_pdf, pagesize=landscape(A4), topMargin=24, bottomMargin=24)
    styles = getSampleStyleSheet()
    totals = plan_payload.get("totals") or {}

    story: list[Any] = [
        Paragraph(
            f"<b>StockMind Purchase Plan: {xml_escape(str(neutralize_formula_cell(plan_name)))}</b>",
            styles["Title"],
        ),
        Paragraph(
            f"Workspace: {xml_escape(str(neutralize_formula_cell(workspace_name)))} | "
            f"Status: {xml_escape(str(plan_payload.get('status', 'draft')))} | "
            f"Currency: {xml_escape(currency)} | "
            f"Funded Spend: {xml_escape(_format_minor(totals.get('funded_cost_minor'), currency))}",
            styles["Normal"],
        ),
        Spacer(1, 12),
    ]

    table_data: list[list[str]] = [
        [
            "SKU",
            "Product",
            "Location",
            "Supplier",
            "Avail",
            "Order Qty",
            "Unit Cost",
            "Line Cost",
            "Status",
        ]
    ]
    for line in lines[:200]:
        table_data.append(
            [
                str(neutralize_formula_cell(str(line.get("sku") or ""))),
                str(neutralize_formula_cell(str(line.get("product_name") or "")))[:32],
                str(neutralize_formula_cell(str(line.get("location_code") or ""))),
                str(neutralize_formula_cell(str(line.get("supplier_name") or "")))[:24],
                str(line.get("available_stock") or "0"),
                str(
                    line.get("override_qty")
                    if line.get("override_qty") is not None
                    else line.get("recommended_order_qty") or "0"
                ),
                _format_minor(line.get("unit_cost_minor"), currency),
                _format_minor(line.get("line_cost_minor"), currency),
                str(line.get("status_flag") or ""),
            ]
        )

    tbl = Table(table_data, repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F172A")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
            ]
        )
    )
    story.append(tbl)
    doc.build(story)
    return buf_pdf.getvalue(), f"stockmind_{safe_slug}.pdf", "application/pdf"
