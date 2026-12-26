"""Secure CSV/XLSX parser with macro, zip-bomb, formula, number, and date guards."""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import openpyxl

from app.core.errors import AppError

_MAX_XLSX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
_MAX_XLSX_ENTRY_BYTES = 25 * 1024 * 1024
_MAX_XLSX_COMPRESSION_RATIO = 100.0

_PLAIN_NUMBER_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
_INTL_GROUPED_RE = re.compile(r"^[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
_INDIAN_GROUPED_RE = re.compile(r"^[+-]?\d{1,2}(?:,\d{2})*,\d{3}(?:\.\d+)?$")
_NUMERIC_EXPR_SIGNED_RE = re.compile(r"^[+-]\s*(?:₹|INR|£|\$)?\s*[\d,]+(?:\.\d+)?$")

_SLASH_OR_DASH_DMY_RE = re.compile(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$")
_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")

_DATASET_ALIASES: dict[str, dict[str, list[str]]] = {
    "sales_history": {
        "external_line_id": ["external_line_id", "line_id", "order_line_id"],
        "external_order_id": ["external_order_id", "order_id", "invoice", "invoice_no"],
        "sale_date": ["sale_date", "order_date", "date", "business_date", "invoicedate"],
        "sku": ["sku", "stockcode", "item_code", "product_sku"],
        "location_code": ["location_code", "warehouse", "warehouse_code", "location"],
        "quantity": ["quantity", "qty", "units_sold"],
        "unit": ["unit", "uom"],
        "unit_price_minor": ["unit_price_minor", "price_minor"],
        "unit_price": ["unit_price", "price"],
        "currency": ["currency"],
        "status": ["status", "line_status"],
        "is_promo": ["is_promo", "promo"],
        "stockout_censored": ["stockout_censored", "censored"],
    },
    "stock_snapshot": {
        "sku": ["sku", "stockcode", "item_code"],
        "location_code": ["location_code", "warehouse", "warehouse_code", "location"],
        "as_of_at": ["as_of_at", "as_of_date", "snapshot_at", "date"],
        "physical_on_hand": ["physical_on_hand", "on_hand", "stock_on_hand", "qty_on_hand"],
        "reserved_units": ["reserved_units", "reserved", "committed"],
        "unavailable_units": ["unavailable_units", "unavailable", "damaged"],
        "unit": ["unit", "uom"],
    },
    "products_suppliers": {
        "sku": ["sku", "item_code"],
        "product_name": ["product_name", "name", "description"],
        "category": ["category"],
        "base_unit": ["base_unit", "unit", "uom"],
        "status": ["status"],
        "currency": ["currency"],
        "selling_price_minor": ["selling_price_minor", "selling_price"],
        "supplier_code": ["supplier_code", "vendor_code"],
        "supplier_name": ["supplier_name", "vendor_name", "supplier"],
        "lead_time_days": ["lead_time_days", "lead_time"],
        "purchase_unit": ["purchase_unit"],
        "unit_conversion_factor": ["unit_conversion_factor", "conversion_factor"],
        "moq_units": ["moq_units", "moq"],
        "pack_size_units": ["pack_size_units", "pack_size"],
        "unit_cost_minor": ["unit_cost_minor", "cost_minor"],
        "unit_cost": ["unit_cost", "cost"],
        "min_order_value_minor": ["min_order_value_minor", "mov_minor"],
        "landed_charge_minor": ["landed_charge_minor"],
    },
    "open_pos": {
        "po_number": ["po_number", "po_no", "purchase_order"],
        "po_line_ref": ["po_line_ref", "line_ref", "line_no"],
        "supplier_code": ["supplier_code", "vendor_code"],
        "location_code": ["location_code", "warehouse", "warehouse_code"],
        "sku": ["sku", "item_code"],
        "order_date": ["order_date", "po_date"],
        "expected_arrival_date": ["expected_arrival_date", "due_date", "eta"],
        "ordered_qty": ["ordered_qty", "qty_ordered", "quantity"],
        "received_qty": ["received_qty", "qty_received"],
        "cancelled_qty": ["cancelled_qty", "qty_cancelled"],
        "already_in_stock_qty": ["already_in_stock_qty"],
        "unit": ["unit", "uom"],
        "unit_conversion_factor": ["unit_conversion_factor"],
        "unit_cost_minor": ["unit_cost_minor"],
        "currency": ["currency"],
        "confirmed": ["confirmed", "is_confirmed"],
    },
    "promotions": {
        "sku": ["sku"],
        "location_code": ["location_code", "warehouse", "warehouse_code"],
        "promo_date": ["promo_date", "date"],
        "promo_uplift_pct": ["promo_uplift_pct", "uplift_pct"],
    },
}

_DATE_FIELDS = {"sale_date", "as_of_at", "order_date", "expected_arrival_date", "promo_date"}


@dataclass(slots=True)
class ParsedSheet:
    sheets: list[str]
    selected_sheet: str | None
    headers: list[str]
    rows: list[dict[str, Any]]
    formula_cells_by_row: dict[int, list[tuple[str, str]]]


def is_unsafe_formula_text(raw: Any) -> bool:
    """Return True if a spreadsheet cell text is an unescaped dangerous formula."""
    if not isinstance(raw, str):
        return False
    if not raw:
        return False
    if raw.startswith("'"):
        return False
    stripped = raw.lstrip(" ")
    if not stripped:
        return False
    first = raw[0]
    if first in {"\t", "\r", "\n"}:
        return True
    first_stripped = stripped[0]
    if first_stripped in {"=", "@"}:
        return True
    if first_stripped in {"+", "-"}:
        return not bool(_NUMERIC_EXPR_SIGNED_RE.match(stripped))
    return False


def validate_upload_file(filename: str, content: bytes, max_bytes: int) -> str:
    """Validate extension, size, macro absence, and zip bomb safety; return format."""
    if len(content) > max_bytes:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            f"Upload exceeds maximum allowed size of {max_bytes // (1024 * 1024)} MB.",
        )
    if not content:
        raise AppError(422, "VALIDATION_ERROR", "Uploaded file is empty.")

    lower = (filename or "").lower().strip()
    if lower.endswith(".xlsm") or lower.endswith(".xls"):
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "Legacy .xls and macro-enabled .xlsm files are rejected; upload .csv or .xlsx.",
        )
    if lower.endswith(".csv"):
        return "csv"
    if lower.endswith(".xlsx"):
        _validate_xlsx_zip_safety(content)
        return "xlsx"
    raise AppError(422, "VALIDATION_ERROR", "Only .csv and .xlsx files are supported.")


def _validate_xlsx_zip_safety(content: bytes) -> None:
    buf = io.BytesIO(content)
    if not zipfile.is_zipfile(buf):
        raise AppError(422, "VALIDATION_ERROR", "Invalid .xlsx archive.")
    buf.seek(0)
    try:
        with zipfile.ZipFile(buf, "r") as zf:
            total_uncompressed = 0
            for info in zf.infolist():
                name_lower = info.filename.lower()
                if "vbaproject.bin" in name_lower or name_lower.endswith(".bin"):
                    raise AppError(
                        422,
                        "VALIDATION_ERROR",
                        "Embedded VBA macros (vbaProject.bin) are rejected.",
                    )
                if info.file_size > _MAX_XLSX_ENTRY_BYTES:
                    raise AppError(
                        422,
                        "VALIDATION_ERROR",
                        "Spreadsheet archive entry exceeds safe size limits.",
                    )
                total_uncompressed += info.file_size
                if total_uncompressed > _MAX_XLSX_UNCOMPRESSED_BYTES:
                    raise AppError(
                        422,
                        "VALIDATION_ERROR",
                        "Spreadsheet archive exceeds safe total uncompressed size.",
                    )
                if info.compress_size > 0 and info.file_size > 100_000:
                    ratio = info.file_size / info.compress_size
                    if ratio > _MAX_XLSX_COMPRESSION_RATIO:
                        raise AppError(
                            422,
                            "VALIDATION_ERROR",
                            "Spreadsheet archive exceeds safe decompression ratio.",
                        )
    except zipfile.BadZipFile as exc:
        raise AppError(422, "VALIDATION_ERROR", "Corrupted .xlsx zip archive.") from exc


def _cell_to_text(cell_val: Any, number_format: str | None = None) -> str | None:
    """Convert cell value to string preserving leading zeros and preventing float `.0` drift."""
    if cell_val is None:
        return None
    if isinstance(cell_val, datetime):
        if cell_val.tzinfo is None:
            return cell_val.replace(tzinfo=UTC).isoformat()
        return cell_val.astimezone(UTC).isoformat()
    if isinstance(cell_val, date):
        return cell_val.isoformat()
    if isinstance(cell_val, bool):
        return "true" if cell_val else "false"
    if isinstance(cell_val, int):
        s = str(cell_val)
        if number_format and set(number_format) == {"0"} and len(number_format) > len(s):
            return s.zfill(len(number_format))
        return s
    if isinstance(cell_val, float):
        if cell_val.is_integer():
            return str(int(cell_val))
        return format(cell_val, "g")
    text = str(cell_val)
    return text if text != "" else None


def parse_tabular_file(
    *,
    file_format: str,
    content: bytes,
    sheet_name: str | None = None,
    max_rows: int = 50_000,
) -> ParsedSheet:
    """Parse CSV or XLSX into normalized row dictionaries plus unsafe formula scan."""
    if file_format == "csv":
        return _parse_csv(content, max_rows=max_rows)
    return _parse_xlsx(content, sheet_name=sheet_name, max_rows=max_rows)


def _parse_csv(content: bytes, *, max_rows: int) -> ParsedSheet:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("latin-1")

    reader = csv.reader(io.StringIO(text))
    rows_raw = list(reader)
    if not rows_raw:
        raise AppError(422, "VALIDATION_ERROR", "CSV file contains no header row.")

    headers = [str(h).strip() for h in rows_raw[0]]
    if not any(headers):
        raise AppError(422, "VALIDATION_ERROR", "CSV header row is empty.")

    data_rows = rows_raw[1:]
    if len(data_rows) > max_rows:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            f"Upload has {len(data_rows)} rows, exceeding max {max_rows} rows.",
        )

    parsed_rows: list[dict[str, Any]] = []
    formula_cells: dict[int, list[tuple[str, str]]] = {}

    for idx, raw_vals in enumerate(data_rows, start=2):
        if not any(str(v).strip() for v in raw_vals):
            continue
        row_dict: dict[str, Any] = {}
        for col_idx, col_name in enumerate(headers):
            if not col_name:
                continue
            val = raw_vals[col_idx] if col_idx < len(raw_vals) else ""
            if val == "":
                row_dict[col_name] = None
            else:
                if is_unsafe_formula_text(val):
                    formula_cells.setdefault(idx, []).append((col_name, val))
                row_dict[col_name] = val
        parsed_rows.append({"_row_number": idx, **row_dict})

    return ParsedSheet(
        sheets=["csv"],
        selected_sheet="csv",
        headers=[h for h in headers if h],
        rows=parsed_rows,
        formula_cells_by_row=formula_cells,
    )


def _parse_xlsx(content: bytes, *, sheet_name: str | None, max_rows: int) -> ParsedSheet:
    buf_val = io.BytesIO(content)
    buf_raw = io.BytesIO(content)
    wb_val = openpyxl.load_workbook(buf_val, read_only=True, data_only=True)
    wb_raw = openpyxl.load_workbook(buf_raw, read_only=True, data_only=False)
    try:
        sheets = list(wb_val.sheetnames)
        if not sheets:
            raise AppError(422, "VALIDATION_ERROR", "Workbook contains no sheets.")
        target_sheet = sheet_name if sheet_name and sheet_name in sheets else sheets[0]
        if sheet_name and sheet_name not in sheets:
            raise AppError(
                422, "VALIDATION_ERROR", f"Sheet '{sheet_name}' not found in workbook."
            )

        ws_val = wb_val[target_sheet]
        ws_raw = wb_raw[target_sheet]

        val_iter = ws_val.iter_rows(values_only=False)
        raw_iter = ws_raw.iter_rows(values_only=True)

        try:
            header_cells = next(val_iter)
            next(raw_iter)
        except StopIteration as exc:
            raise AppError(422, "VALIDATION_ERROR", "Worksheet is empty.") from exc

        headers = [(_cell_to_text(c.value) or "").strip() for c in header_cells]
        if not any(headers):
            raise AppError(422, "VALIDATION_ERROR", "Worksheet header row is empty.")

        parsed_rows: list[dict[str, Any]] = []
        formula_cells: dict[int, list[tuple[str, str]]] = {}

        row_count = 0
        for row_num, (val_cells, raw_vals) in enumerate(zip(val_iter, raw_iter, strict=False), start=2):
            row_count += 1
            if row_count > max_rows:
                raise AppError(
                    422,
                    "VALIDATION_ERROR",
                    f"Upload exceeds max {max_rows} rows.",
                )

            row_dict: dict[str, Any] = {}
            has_any = False
            for col_idx, col_name in enumerate(headers):
                if not col_name:
                    continue
                val_cell = val_cells[col_idx] if col_idx < len(val_cells) else None
                raw_val = raw_vals[col_idx] if col_idx < len(raw_vals) else None

                if isinstance(raw_val, str) and is_unsafe_formula_text(raw_val):
                    formula_cells.setdefault(row_num, []).append((col_name, raw_val))
                    row_dict[col_name] = raw_val
                    has_any = True
                    continue

                text_val = (
                    _cell_to_text(val_cell.value, val_cell.number_format)
                    if val_cell is not None
                    else None
                )
                if text_val is not None:
                    has_any = True
                    if is_unsafe_formula_text(text_val):
                        formula_cells.setdefault(row_num, []).append((col_name, text_val))
                row_dict[col_name] = text_val

            if has_any:
                parsed_rows.append({"_row_number": row_num, **row_dict})

        return ParsedSheet(
            sheets=sheets,
            selected_sheet=target_sheet,
            headers=[h for h in headers if h],
            rows=parsed_rows,
            formula_cells_by_row=formula_cells,
        )
    finally:
        wb_val.close()
        wb_raw.close()


def suggest_column_mapping(dataset_type: str, detected_columns: list[str]) -> dict[str, str]:
    """Infer canonical field -> uploaded column name mapping."""
    aliases = _DATASET_ALIASES.get(dataset_type, {})
    normalized_cols = {c.lower().strip().replace(" ", "_"): c for c in detected_columns}
    mapping: dict[str, str] = {}
    for target_field, candidates in aliases.items():
        for alias in candidates:
            if alias in normalized_cols:
                mapping[target_field] = normalized_cols[alias]
                break
    return mapping


def parse_localized_decimal(raw: Any) -> Decimal | None:
    """Parse Indian (1,25,000.50) and international (125,000.50) numbers.

    Returns None when cell is blank/None (NEVER coerces blank to 0).
    Raises ValueError on malformed numeric text.
    """
    if raw is None:
        return None
    if isinstance(raw, Decimal):
        return raw
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return Decimal(str(raw))

    text = str(raw).strip()
    if not text:
        return None
    for prefix in ("₹", "INR", "£", "$"):
        if text.upper().startswith(prefix):
            text = text[len(prefix) :].strip()
    text = text.replace(" ", "")

    if not (
        _PLAIN_NUMBER_RE.match(text)
        or _INTL_GROUPED_RE.match(text)
        or _INDIAN_GROUPED_RE.match(text)
    ):
        raise ValueError(f"Invalid numeric value '{raw}'.")

    cleaned = text.replace(",", "")
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid numeric value '{raw}'.") from exc


def detect_ambiguous_dates(
    rows: list[dict[str, Any]],
    mapping: dict[str, str],
) -> list[dict[str, Any]]:
    """Detect slash/dash dates like 04/07/2026 where DD/MM vs MM/DD is ambiguous."""
    ambiguous: list[dict[str, Any]] = []
    seen: set[str] = set()
    for target_field in _DATE_FIELDS:
        col_name = mapping.get(target_field)
        if not col_name:
            continue
        for row in rows:
            raw = row.get(col_name)
            if not isinstance(raw, str):
                continue
            val = raw.strip()
            match = _SLASH_OR_DASH_DMY_RE.match(val)
            if not match:
                continue
            p1, p2, _year = int(match.group(1)), int(match.group(2)), int(match.group(3))
            if 1 <= p1 <= 12 and 1 <= p2 <= 12 and p1 != p2 and val not in seen:
                seen.add(val)
                ambiguous.append(
                    {
                        "row_number": row.get("_row_number"),
                        "field": target_field,
                        "value": val,
                    }
                )
                if len(ambiguous) >= 20:
                    return ambiguous
    return ambiguous


def parse_date_value(raw: Any, preference: str | None = None) -> date | None:
    """Parse ISO or DMY/MDY date string cleanly without silent guessing on ambiguity."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw

    text = str(raw).strip()
    if not text:
        return None

    iso_match = _ISO_DATE_RE.match(text)
    if iso_match:
        return date(int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3)))

    if "T" in text or (len(text) > 10 and ":" in text):
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return dt.date()
        except ValueError:
            pass

    slash_match = _SLASH_OR_DASH_DMY_RE.match(text)
    if slash_match:
        a, b, year = int(slash_match.group(1)), int(slash_match.group(2)), int(slash_match.group(3))
        if a > 12:
            return date(year, b, a)
        if b > 12:
            return date(year, a, b)
        if a == b:
            return date(year, a, b)
        if preference == "DMY":
            return date(year, b, a)
        if preference == "MDY":
            return date(year, a, b)
        raise ValueError(f"Ambiguous date '{text}' requires DMY or MDY preference.")

    for fmt in ("%d-%b-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue

    raise ValueError(f"Unrecognized date format '{raw}'.")


def parse_datetime_utc(raw: Any, preference: str | None = None) -> datetime | None:
    """Parse timestamp string or date string into UTC datetime."""
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=UTC) if raw.tzinfo is None else raw.astimezone(UTC)
    if isinstance(raw, date):
        return datetime(raw.year, raw.month, raw.day, tzinfo=UTC)

    text = str(raw).strip()
    if not text:
        return None
    if "T" in text or ":" in text:
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
        except ValueError:
            pass

    parsed_date = parse_date_value(text, preference=preference)
    if parsed_date is None:
        return None
    return datetime(parsed_date.year, parsed_date.month, parsed_date.day, tzinfo=UTC)


def parse_bool_flag(raw: Any, default: bool = False) -> bool:
    """Parse boolean flag strings safely."""
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    text = str(raw).strip().lower()
    if not text:
        return default
    if text in {"1", "true", "yes", "y"}:
        return True
    if text in {"0", "false", "no", "n"}:
        return False
    raise ValueError(f"Invalid boolean flag '{raw}'.")
