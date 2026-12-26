"""Generate the independent second dataset (Indian electrical & hardware distributor).

Creates:
- fixtures/second_dataset/products_suppliers.xlsx
- fixtures/second_dataset/sales_history.csv
- fixtures/second_dataset/stock_snapshot.csv
- fixtures/second_dataset/open_pos.csv

Dataset properties:
- 8 SKUs across 2 warehouse locations (DEL-WH1, PNQ-WH2)
- Leading-zero SKU '00412' preserved as text in XLSX and CSV
- Indian comma formatting '1,25,000.50' in both sales unit_price and stock physical_on_hand
- DMY dates ('04/07/2026', etc.) requiring explicit DMY disambiguation
- Sales returns ('returned') and cancellations ('cancelled')
- Partial open POs (ordered > received + cancelled + already_in_stock) + later/unconfirmed POs
- 1 missing-cost SKU ('ELEC-SURGE-6A') to verify MISSING_PURCHASE_COST approval block
"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

import openpyxl

REPO_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = REPO_ROOT / "fixtures" / "second_dataset"

SKUS = [
    {
        "sku": "00412",
        "product_name": "1.5 sqmm FR PVC Copper Cable (90m)",
        "category": "Cables & Wires",
        "base_unit": "coil",
        "status": "active",
        "currency": "INR",
        "selling_price_minor": 185000,
        "supplier_code": "SUP-POLYCAB",
        "supplier_name": "Polycab India Distributors",
        "lead_time_days": 5,
        "purchase_unit": "coil",
        "unit_conversion_factor": "1",
        "moq_units": "20",
        "pack_size_units": "10",
        "unit_cost_minor": 145000,
        "min_order_value_minor": 1000000,
        "landed_charge_minor": 50000,
        "base_daily_del": 14,
        "base_daily_pnq": 10,
        "del_stock": ("40", "8", "2"),
        "pnq_stock": ("150", "10", "0"),
    },
    {
        "sku": "ELEC-MCB-32A",
        "product_name": "32A Double Pole MCB Breaker",
        "category": "Switchgear",
        "base_unit": "unit",
        "status": "active",
        "currency": "INR",
        "selling_price_minor": 59000,
        "supplier_code": "SUP-SCHNEIDER",
        "supplier_name": "Schneider Electric Trade",
        "lead_time_days": 7,
        "purchase_unit": "unit",
        "unit_conversion_factor": "1",
        "moq_units": "24",
        "pack_size_units": "12",
        "unit_cost_minor": 42000,
        "min_order_value_minor": 800000,
        "landed_charge_minor": 35000,
        "base_daily_del": 8,
        "base_daily_pnq": 6,
        "del_stock": ("20", "4", "2"),
        "pnq_stock": ("18", "2", "0"),
    },
    {
        "sku": "ELEC-LED-18W",
        "product_name": "18W Cool Daylight LED Batten",
        "category": "Lighting",
        "base_unit": "unit",
        "status": "active",
        "currency": "INR",
        "selling_price_minor": 28000,
        "supplier_code": "SUP-HAVELLS",
        "supplier_name": "Havells Lighting Depot",
        "lead_time_days": 4,
        "purchase_unit": "unit",
        "unit_conversion_factor": "1",
        "moq_units": "30",
        "pack_size_units": "10",
        "unit_cost_minor": 18500,
        "min_order_value_minor": 500000,
        "landed_charge_minor": 25000,
        "base_daily_del": 18,
        "base_daily_pnq": 12,
        "del_stock": ("25", "5", "0"),
        "pnq_stock": ("220", "10", "5"),
    },
    {
        "sku": "HW-ANCHOR-M10",
        "product_name": "M10 Sleeve Anchor Bolt (50pk)",
        "category": "Fasteners",
        "base_unit": "box",
        "status": "active",
        "currency": "INR",
        "selling_price_minor": 132000,
        "supplier_code": "SUP-HILTI",
        "supplier_name": "Hilti Fasteners India",
        "lead_time_days": 10,
        "purchase_unit": "box",
        "unit_conversion_factor": "1",
        "moq_units": "10",
        "pack_size_units": "5",
        "unit_cost_minor": 95000,
        "min_order_value_minor": 600000,
        "landed_charge_minor": 30000,
        "base_daily_del": 4,
        "base_daily_pnq": 3,
        "del_stock": ("14", "2", "1"),
        "pnq_stock": ("120", "0", "0"),
    },
    {
        "sku": "ELEC-FAN-1200",
        "product_name": "1200mm High-Speed Ceiling Fan",
        "category": "Appliances",
        "base_unit": "unit",
        "status": "active",
        "currency": "INR",
        "selling_price_minor": 229000,
        "supplier_code": "SUP-HAVELLS",
        "supplier_name": "Havells Lighting Depot",
        "lead_time_days": 6,
        "purchase_unit": "unit",
        "unit_conversion_factor": "1",
        "moq_units": "12",
        "pack_size_units": "4",
        "unit_cost_minor": 165000,
        "min_order_value_minor": 500000,
        "landed_charge_minor": 25000,
        "base_daily_del": 5,
        "base_daily_pnq": 4,
        "del_stock": ("12", "2", "0"),
        "pnq_stock": ("15", "3", "0"),
    },
    {
        "sku": "ELEC-CONDUIT-25",
        "product_name": "25mm Heavy PVC Conduit Bundle",
        "category": "Conduits",
        "base_unit": "bundle",
        "status": "active",
        "currency": "INR",
        "selling_price_minor": 98000,
        "supplier_code": "SUP-POLYCAB",
        "supplier_name": "Polycab India Distributors",
        "lead_time_days": 5,
        "purchase_unit": "bundle",
        "unit_conversion_factor": "1",
        "moq_units": "15",
        "pack_size_units": "5",
        "unit_cost_minor": 72000,
        "min_order_value_minor": 1000000,
        "landed_charge_minor": 50000,
        "base_daily_del": 6,
        "base_daily_pnq": 5,
        "del_stock": ("18", "0", "0"),
        "pnq_stock": ("1,25,000.50", "50", "10"),
    },
    {
        "sku": "HW-DRILL-SDS",
        "product_name": "SDS-Plus 10mm Masonry Drill Set",
        "category": "Tools",
        "base_unit": "set",
        "status": "active",
        "currency": "INR",
        "selling_price_minor": 89000,
        "supplier_code": "SUP-HILTI",
        "supplier_name": "Hilti Fasteners India",
        "lead_time_days": 12,
        "purchase_unit": "set",
        "unit_conversion_factor": "1",
        "moq_units": "10",
        "pack_size_units": "5",
        "unit_cost_minor": 64000,
        "min_order_value_minor": 600000,
        "landed_charge_minor": 30000,
        "base_daily_del": 3,
        "base_daily_pnq": 2,
        "del_stock": ("10", "1", "0"),
        "pnq_stock": ("80", "0", "0"),
    },
    {
        "sku": "ELEC-SURGE-6A",
        "product_name": "6A Surge Protector Strip (Missing Cost)",
        "category": "Accessories",
        "base_unit": "unit",
        "status": "active",
        "currency": "INR",
        "selling_price_minor": 55000,
        "supplier_code": "SUP-SCHNEIDER",
        "supplier_name": "Schneider Electric Trade",
        "lead_time_days": 7,
        "purchase_unit": "unit",
        "unit_conversion_factor": "1",
        "moq_units": "20",
        "pack_size_units": "10",
        "unit_cost_minor": None,
        "min_order_value_minor": 800000,
        "landed_charge_minor": 35000,
        "base_daily_del": 7,
        "base_daily_pnq": 5,
        "del_stock": ("2", "0", "0"),
        "pnq_stock": ("3", "0", "0"),
    },
]


def _dmy(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def write_products_suppliers_xlsx() -> None:
    headers = [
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
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "products_suppliers"
    ws.append(headers)
    for item in SKUS:
        ws.append(
            [
                str(item["sku"]),
                item["product_name"],
                item["category"],
                item["base_unit"],
                item["status"],
                item["currency"],
                item["selling_price_minor"],
                item["supplier_code"],
                item["supplier_name"],
                item["lead_time_days"],
                item["purchase_unit"],
                item["unit_conversion_factor"],
                item["moq_units"],
                item["pack_size_units"],
                "" if item["unit_cost_minor"] is None else item["unit_cost_minor"],
                item["min_order_value_minor"],
                item["landed_charge_minor"],
            ]
        )

    for row in ws.iter_rows(min_row=1, max_row=len(SKUS) + 1):
        row[0].number_format = "@"

    wb.save(OUT_DIR / "products_suppliers.xlsx")


def write_sales_history_csv() -> None:
    rng = random.Random(20260704)
    as_of = date(2026, 7, 4)
    start_date = as_of - timedelta(days=41)  # 42 days ending 04/07/2026

    headers = [
        "external_line_id",
        "external_order_id",
        "sale_date",
        "sku",
        "location_code",
        "quantity",
        "unit",
        "unit_price",
        "currency",
        "status",
        "is_promo",
        "stockout_censored",
    ]
    rows: list[list[str]] = []
    line_seq = 1

    for day_offset in range(42):
        cur_date = start_date + timedelta(days=day_offset)
        date_str = _dmy(cur_date)
        wd_mult = 0.7 if cur_date.weekday() == 6 else (1.15 if cur_date.weekday() in (1, 4) else 1.0)
        is_promo_day = day_offset in (14, 15, 28, 29)

        for item in SKUS:
            for loc_code, base_rate in (
                ("DEL-WH1", item["base_daily_del"]),
                ("PNQ-WH2", item["base_daily_pnq"]),
            ):
                if item["sku"] == "HW-DRILL-SDS" and day_offset % 3 == 1:
                    # Intermittent tool demand
                    continue
                qty = max(1, int(round(base_rate * wd_mult * rng.uniform(0.8, 1.25))))
                if is_promo_day and item["sku"] in ("00412", "ELEC-LED-18W"):
                    qty = int(round(qty * 1.35))

                price_major = item["selling_price_minor"] / 100.0
                # Use Indian comma formatting '1,25,000.50' on an institutional bulk switchgear order
                if (
                    cur_date == as_of
                    and item["sku"] == "ELEC-MCB-32A"
                    and loc_code == "DEL-WH1"
                ):
                    price_str = "1,25,000.50"
                else:
                    price_str = f"{price_major:,.2f}"

                stockout_flag = (
                    "true"
                    if (day_offset == 35 and item["sku"] == "ELEC-FAN-1200" and loc_code == "DEL-WH1")
                    else "false"
                )
                rows.append(
                    [
                        f"BHE-L{line_seq:05d}",
                        f"BHE-ORD-{cur_date.strftime('%Y%m%d')}-{loc_code}",
                        date_str,
                        str(item["sku"]),
                        loc_code,
                        str(qty),
                        str(item["base_unit"]),
                        price_str,
                        "INR",
                        "sold",
                        "true" if is_promo_day else "false",
                        stockout_flag,
                    ]
                )
                line_seq += 1

    # Add explicit sales returns and cancelled orders
    extra_events = [
        ("2026-06-29", date(2026, 6, 29), "00412", "DEL-WH1", "3", "coil", "1,850.00", "returned"),
        ("2026-07-01", date(2026, 7, 1), "ELEC-MCB-32A", "PNQ-WH2", "2", "unit", "590.00", "returned"),
        ("2026-07-02", date(2026, 7, 2), "ELEC-LED-18W", "DEL-WH1", "5", "unit", "280.00", "returned"),
        ("2026-07-03", date(2026, 7, 3), "HW-ANCHOR-M10", "DEL-WH1", "1", "box", "1,320.00", "returned"),
        ("2026-07-03", date(2026, 7, 3), "ELEC-FAN-1200", "DEL-WH1", "2", "unit", "2,290.00", "cancelled"),
        ("2026-07-04", date(2026, 7, 4), "00412", "PNQ-WH2", "4", "coil", "1,850.00", "cancelled"),
    ]
    for _tag, ev_date, sku, loc, qty, unit, price_s, st in extra_events:
        rows.append(
            [
                f"BHE-L{line_seq:05d}",
                f"BHE-ADJ-{line_seq:05d}",
                _dmy(ev_date),
                sku,
                loc,
                qty,
                unit,
                price_s,
                "INR",
                st,
                "false",
                "false",
            ]
        )
        line_seq += 1

    with (OUT_DIR / "sales_history.csv").open("w", newline="", encoding="utf-8") as fp:
        writer = csv.writer(fp)
        writer.writerow(headers)
        writer.writerows(rows)


def write_stock_snapshot_csv() -> None:
    headers = [
        "sku",
        "location_code",
        "as_of_at",
        "physical_on_hand",
        "reserved_units",
        "unavailable_units",
        "unit",
    ]
    rows: list[list[str]] = []
    for item in SKUS:
        for loc_code, tup in (
            ("DEL-WH1", item["del_stock"]),
            ("PNQ-WH2", item["pnq_stock"]),
        ):
            on_hand, reserved, unavailable = tup
            rows.append(
                [
                    str(item["sku"]),
                    loc_code,
                    "04/07/2026",
                    on_hand,
                    reserved,
                    unavailable,
                    str(item["base_unit"]),
                ]
            )
    with (OUT_DIR / "stock_snapshot.csv").open("w", newline="", encoding="utf-8") as fp:
        writer = csv.writer(fp)
        writer.writerow(headers)
        writer.writerows(rows)


def write_open_pos_csv() -> None:
    headers = [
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
    rows = [
        # Partial PO arriving inside protection window (eligible = 100 - 40 - 10 - 0 = 50)
        [
            "PO-BHE-2026-01",
            "1",
            "SUP-POLYCAB",
            "DEL-WH1",
            "00412",
            "02/07/2026",
            "08/07/2026",
            "100",
            "40",
            "10",
            "0",
            "coil",
            "1",
            "145000",
            "INR",
            "true",
        ],
        # Partial PO with already_in_stock_qty (eligible = 80 - 30 - 0 - 10 = 40)
        [
            "PO-BHE-2026-02",
            "1",
            "SUP-SCHNEIDER",
            "PNQ-WH2",
            "ELEC-MCB-32A",
            "01/07/2026",
            "10/07/2026",
            "80",
            "30",
            "0",
            "10",
            "unit",
            "1",
            "42000",
            "INR",
            "true",
        ],
        # Later PO arriving beyond H = L + R (4 + 7 = 11 days -> later_inbound = 60)
        [
            "PO-BHE-2026-03",
            "1",
            "SUP-HAVELLS",
            "DEL-WH1",
            "ELEC-LED-18W",
            "03/07/2026",
            "05/08/2026",
            "60",
            "0",
            "0",
            "0",
            "unit",
            "1",
            "18500",
            "INR",
            "true",
        ],
        # Unconfirmed draft PO (must NOT reduce raw need)
        [
            "PO-BHE-2026-04",
            "1",
            "SUP-HILTI",
            "DEL-WH1",
            "HW-ANCHOR-M10",
            "04/07/2026",
            "09/07/2026",
            "40",
            "0",
            "0",
            "0",
            "box",
            "1",
            "95000",
            "INR",
            "false",
        ],
    ]
    with (OUT_DIR / "open_pos.csv").open("w", newline="", encoding="utf-8") as fp:
        writer = csv.writer(fp)
        writer.writerow(headers)
        writer.writerows(rows)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    write_products_suppliers_xlsx()
    write_sales_history_csv()
    write_stock_snapshot_csv()
    write_open_pos_csv()
    print(f"Generated second dataset fixtures in {OUT_DIR}")


if __name__ == "__main__":
    main()
