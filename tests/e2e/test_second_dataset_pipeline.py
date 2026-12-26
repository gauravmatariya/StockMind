"""End-to-end verification of the second independent dataset (Indian electrical & hardware distributor).

Tests full cycle against an isolated TEST_DATABASE_URL SQLite DB:
  1. Workspace bootstrap (INR, Asia/Kolkata, DEL-WH1 + PNQ-WH2)
  2. Upload -> preview -> commit products_suppliers.xlsx (preserving leading-zero SKU '00412' & 1 missing cost)
  3. Upload -> ambiguous date confirmation (422 AMBIGUOUS_DATE_FORMAT -> DMY '04/07/2026' = 2026-07-04)
     -> preview -> commit sales_history.csv (Indian comma '1,25,000.50', returns, cancellations)
  4. Upload -> DMY confirm -> preview -> commit stock_snapshot.csv ('1,25,000.50' physical stock)
  5. Upload -> DMY confirm -> preview -> commit open_pos.csv (partial POs, later PO, unconfirmed PO)
  6. Forecast run -> rolling backtests across 16 SKU-location pairs
  7. Plan creation -> verify inbound math, leading-zero SKU, and blocked_missing_cost
  8. Submit & attempt approval -> verify 422 MISSING_PURCHASE_COST block
  9. Remediate missing cost -> re-plan -> submit -> approve -> export CSV/XLSX/PDF & verify outputs
"""

from __future__ import annotations

import io
import os
import sys
import time
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
FIXTURES_DIR = REPO_ROOT / "fixtures" / "second_dataset"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.auth.jwt import TokenClaims, verify_bearer_token  # noqa: E402
from app.core.config import clear_settings_cache  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.models import (  # noqa: E402
    ForecastPrediction,
    Location,
    OrderLine,
    Product,
    Return,
    StockSnapshot,
    SupplierProduct,
)
from app.db.session import get_engine, get_session_factory, reset_db_engine  # noqa: E402
from app.main import create_app  # noqa: E402


class _ActorAuth:
    def __init__(self) -> None:
        self.users: dict[str, dict[str, Any]] = {}

    def register(self, key: str, *, email: str, full_name: str) -> None:
        now = int(time.time()) - 30
        self.users[key] = {
            "sub": uuid.uuid5(uuid.NAMESPACE_DNS, f"stockmind-second-ds-{key}"),
            "email": email,
            "full_name": full_name,
            "iat": now,
            "exp": now + 3600,
        }

    def dependency(self):
        from fastapi import Header

        def _override(x_test_user: str | None = Header(default=None, alias="X-Test-User")) -> TokenClaims:
            from app.core.errors import AppError

            if not x_test_user or x_test_user not in self.users:
                raise AppError(401, "UNAUTHORIZED", "Missing test actor header.")
            u = self.users[x_test_user]
            return TokenClaims(
                sub=u["sub"],
                email=u["email"],
                full_name=u["full_name"],
                iat=u["iat"],
                exp=u["exp"],
            )

        return _override


def _hdr(user: str, ws_id: str | None = None) -> dict[str, str]:
    out = {"X-Test-User": user}
    if ws_id:
        out["X-Workspace-Id"] = ws_id
    return out


@pytest.fixture()
def isolated_second_dataset_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> dict[str, Any]:
    db_file = tmp_path / "second_dataset_e2e.db"
    export_dir = tmp_path / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("TEST_DATABASE_URL", f"sqlite+pysqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("EXPORT_LOCAL_DIR", str(export_dir))
    clear_settings_cache()
    reset_db_engine()

    engine = get_engine()
    Base.metadata.create_all(engine)

    auth = _ActorAuth()
    auth.register("owner", email="owner@bharatelec.in", full_name="Vikram Owner")
    auth.register("planner", email="planner@bharatelec.in", full_name="Neha Planner")
    auth.register("approver", email="approver@bharatelec.in", full_name="Suresh Approver")

    app = create_app()
    app.dependency_overrides[verify_bearer_token] = auth.dependency()

    try:
        with TestClient(app) as client:
            yield {
                "client": client,
                "auth": auth,
                "session_factory": get_session_factory(),
                "db_file": db_file,
            }
    finally:
        app.dependency_overrides.clear()
        reset_db_engine()
        clear_settings_cache()
        os.environ.pop("TEST_DATABASE_URL", None)


def _upload_with_dmy_check(
    client: TestClient,
    *,
    ws_id: str,
    dataset_type: str,
    filepath: Path,
    expect_ambiguous: bool,
) -> dict[str, Any]:
    up = client.post(
        "/api/v1/imports",
        headers=_hdr("planner", ws_id),
        data={"dataset_type": dataset_type},
        files={"file": (filepath.name, filepath.read_bytes(), "application/octet-stream")},
    )
    assert up.status_code == 201, up.text
    up_json = up.json()
    batch_id = up_json["batch_id"]

    if expect_ambiguous:
        assert len(up_json["ambiguous_dates"]) >= 1
        assert any(a["value"] == "04/07/2026" for a in up_json["ambiguous_dates"])
        paused = client.post(
            f"/api/v1/imports/{batch_id}/preview",
            headers=_hdr("planner", ws_id),
            json={},
        )
        assert paused.status_code == 422, paused.text
        assert paused.json()["error"]["code"] == "AMBIGUOUS_DATE_FORMAT"

    prev = client.post(
        f"/api/v1/imports/{batch_id}/preview",
        headers=_hdr("planner", ws_id),
        json={"date_format_preference": "DMY" if expect_ambiguous else None},
    )
    assert prev.status_code == 200, prev.text
    prev_json = prev.json()
    assert prev_json["rejected_rows"] == 0, prev_json["issues"]

    commit = client.post(
        f"/api/v1/imports/{batch_id}/commit",
        headers=_hdr("planner", ws_id),
        json={"idempotency_key": f"second-ds-{dataset_type}-{batch_id}"},
    )
    assert commit.status_code == 200, commit.text
    return {"upload": up_json, "preview": prev_json, "commit": commit.json()}


def test_second_dataset_full_pipeline_and_missing_cost_block(
    isolated_second_dataset_client: dict[str, Any],
) -> None:
    for fname in (
        "products_suppliers.xlsx",
        "sales_history.csv",
        "stock_snapshot.csv",
        "open_pos.csv",
    ):
        assert (FIXTURES_DIR / fname).is_file(), f"Missing fixture {fname}"

    client: TestClient = isolated_second_dataset_client["client"]
    auth: _ActorAuth = isolated_second_dataset_client["auth"]
    sf = isolated_second_dataset_client["session_factory"]

    # 1. Create workspace & invite planner + approver
    ws_resp = client.post(
        "/api/v1/workspaces",
        headers=_hdr("owner"),
        json={
            "name": "Bharat Electrical & Hardware Distributors",
            "currency": "INR",
            "timezone": "Asia/Kolkata",
            "review_interval_days": 7,
            "default_unit": "unit",
            "first_location_code": "DEL-WH1",
            "first_location_name": "Delhi NCR Warehouse",
        },
    )
    assert ws_resp.status_code == 201, ws_resp.text
    ws_id = ws_resp.json()["workspace"]["id"]
    ws_uuid = uuid.UUID(ws_id)

    for role_key in ("planner", "approver"):
        inv = client.post(
            f"/api/v1/workspaces/{ws_id}/invites",
            headers=_hdr("owner"),
            json={
                "email": auth.users[role_key]["email"],
                "role": role_key,
                "can_export": True,
                "expires_in_hours": 24,
            },
        )
        assert inv.status_code == 201, inv.text
        acc = client.post(
            "/api/v1/invites/accept",
            headers=_hdr(role_key),
            json={"token": inv.json()["accept_token"]},
        )
        assert acc.status_code == 200, acc.text

    # 2. Import products_suppliers.xlsx -> sales_history.csv -> stock_snapshot.csv -> open_pos.csv
    res_prod = _upload_with_dmy_check(
        client,
        ws_id=ws_id,
        dataset_type="products_suppliers",
        filepath=FIXTURES_DIR / "products_suppliers.xlsx",
        expect_ambiguous=False,
    )
    assert res_prod["commit"]["committed_rows"] == 8

    res_sales = _upload_with_dmy_check(
        client,
        ws_id=ws_id,
        dataset_type="sales_history",
        filepath=FIXTURES_DIR / "sales_history.csv",
        expect_ambiguous=True,
    )
    assert res_sales["commit"]["committed_rows"] > 600

    res_stock = _upload_with_dmy_check(
        client,
        ws_id=ws_id,
        dataset_type="stock_snapshot",
        filepath=FIXTURES_DIR / "stock_snapshot.csv",
        expect_ambiguous=True,
    )
    assert res_stock["commit"]["committed_rows"] == 16

    res_pos = _upload_with_dmy_check(
        client,
        ws_id=ws_id,
        dataset_type="open_pos",
        filepath=FIXTURES_DIR / "open_pos.csv",
        expect_ambiguous=True,
    )
    assert res_pos["commit"]["committed_rows"] == 4

    # 3. Verify DB integrity: leading zero '00412', 2 locations, DMY date 04/07/2026 -> 2026-07-04,
    #    Indian comma '1,25,000.50' in both sales price and stock on hand, returns & cancellations.
    with sf() as db:
        skus = set(db.scalars(select(Product.sku).where(Product.org_id == ws_uuid)).all())
        assert "00412" in skus
        assert len(skus) == 8

        locs = set(db.scalars(select(Location.code).where(Location.org_id == ws_uuid)).all())
        assert locs == {"DEL-WH1", "PNQ-WH2"}

        july4_lines = db.scalar(
            select(func.count(OrderLine.id)).where(
                OrderLine.org_id == ws_uuid, OrderLine.sale_date == date(2026, 7, 4)
            )
        )
        april7_lines = db.scalar(
            select(func.count(OrderLine.id)).where(
                OrderLine.org_id == ws_uuid, OrderLine.sale_date == date(2026, 4, 7)
            )
        )
        assert july4_lines >= 15
        assert april7_lines == 0

        bulk_price_line = db.scalar(
            select(OrderLine).where(
                OrderLine.org_id == ws_uuid,
                OrderLine.unit_price_minor == 12500050,
            )
        )
        assert bulk_price_line is not None

        conduit_prod = db.scalar(
            select(Product).where(Product.org_id == ws_uuid, Product.sku == "ELEC-CONDUIT-25")
        )
        pnq_loc = db.scalar(
            select(Location).where(Location.org_id == ws_uuid, Location.code == "PNQ-WH2")
        )
        assert conduit_prod is not None and pnq_loc is not None
        conduit_snap = db.scalar(
            select(StockSnapshot).where(
                StockSnapshot.org_id == ws_uuid,
                StockSnapshot.product_id == conduit_prod.id,
                StockSnapshot.location_id == pnq_loc.id,
            )
        )
        assert conduit_snap is not None
        assert Decimal(conduit_snap.physical_on_hand) == Decimal("125000.5000")

        ret_count = db.scalar(select(func.count(Return.id)).where(Return.org_id == ws_uuid))
        cancel_count = db.scalar(
            select(func.count(OrderLine.id)).where(
                OrderLine.org_id == ws_uuid, OrderLine.status == "cancelled"
            )
        )
        assert ret_count == 4
        assert cancel_count == 2

        surge_prod = db.scalar(
            select(Product).where(Product.org_id == ws_uuid, Product.sku == "ELEC-SURGE-6A")
        )
        assert surge_prod is not None
        surge_sp = db.scalar(
            select(SupplierProduct).where(
                SupplierProduct.org_id == ws_uuid, SupplierProduct.product_id == surge_prod.id
            )
        )
        assert surge_sp is not None and surge_sp.unit_cost_minor is None

    # 4. Run Forecast at cutoff 2026-07-04
    fc_resp = client.post(
        "/api/v1/forecasts",
        headers=_hdr("planner", ws_id),
        json={
            "cutoff_date": "2026-07-04",
            "horizon_days": 30,
            "granularity": "daily",
            "idempotency_key": "second-ds-fc-1",
        },
    )
    assert fc_resp.status_code == 202, fc_resp.text
    assert fc_resp.json()["status"] == "completed"

    with sf() as db:
        pred_count = db.scalar(
            select(func.count(ForecastPrediction.id)).where(ForecastPrediction.org_id == ws_uuid)
        )
        assert pred_count == 16 * 30

    # Verify overview readiness flags missing cost SKU
    ov = client.get("/api/v1/overview", headers=_hdr("owner", ws_id))
    assert ov.status_code == 200, ov.text
    readiness = ov.json()["data_readiness"]
    assert readiness["has_sales_history"] is True
    assert readiness["has_stock_snapshot"] is True
    assert readiness["has_supplier_costs"] is False
    assert readiness["can_approve_purchase_plan"] is False
    assert any("ELEC-SURGE-6A" in r for r in readiness["blocking_reasons"])
    assert ov.json()["kpis"]["skus_missing_cost"] == 2

    # 5. Create plan -> verify partial PO inbound & blocked_missing_cost
    plan_resp = client.post(
        "/api/v1/plans",
        headers=_hdr("planner", ws_id),
        json={"name": "July Bharat Electrical Replenishment", "budget_minor": 45000000},
    )
    assert plan_resp.status_code == 201, plan_resp.text
    plan = plan_resp.json()["plan"]
    assert len(plan["lines"]) == 16
    assert plan["totals"]["funded_cost_minor"] <= 45000000

    line_map = {(ln["sku"], ln["location_code"]): ln for ln in plan["lines"]}
    assert Decimal(line_map[("00412", "DEL-WH1")]["eligible_inbound"]) == Decimal("50.0000")
    assert Decimal(line_map[("ELEC-MCB-32A", "PNQ-WH2")]["eligible_inbound"]) == Decimal("40.0000")
    assert Decimal(line_map[("ELEC-LED-18W", "DEL-WH1")]["eligible_inbound"]) == Decimal("0.0000")
    assert Decimal(line_map[("ELEC-LED-18W", "DEL-WH1")]["later_inbound"]) == Decimal("60.0000")
    assert Decimal(line_map[("HW-ANCHOR-M10", "DEL-WH1")]["eligible_inbound"]) == Decimal("0.0000")
    assert line_map[("ELEC-SURGE-6A", "DEL-WH1")]["status_flag"] == "blocked_missing_cost"

    # 6. Submit plan -> attempt approve -> MUST fail with 422 MISSING_PURCHASE_COST
    sub1 = client.post(
        f"/api/v1/plans/{plan['id']}/submit",
        headers=_hdr("planner", ws_id),
        json={"expected_version": plan["version"]},
    )
    assert sub1.status_code == 200, sub1.text
    v2 = sub1.json()["plan"]["version"]

    blocked_app = client.post(
        f"/api/v1/plans/{plan['id']}/approve",
        headers=_hdr("approver", ws_id),
        json={"expected_version": v2},
    )
    assert blocked_app.status_code == 422, blocked_app.text
    assert blocked_app.json()["error"]["code"] == "MISSING_PURCHASE_COST"

    # 7. Remediate missing cost for ELEC-SURGE-6A -> create clean plan -> submit -> approve -> export
    fix_cost = client.post(
        "/api/v1/products",
        headers=_hdr("planner", ws_id),
        json={
            "sku": "ELEC-SURGE-6A",
            "name": "6A Surge Protector Strip",
            "category": "Accessories",
            "base_unit": "unit",
            "selling_price_minor": 55000,
            "supplier_code": "SUP-SCHNEIDER",
            "purchase_unit": "unit",
            "unit_conversion_factor": "1",
            "moq_units": "20",
            "pack_size_units": "10",
            "unit_cost_minor": 36000,
        },
    )
    assert fix_cost.status_code == 201, fix_cost.text

    plan2_resp = client.post(
        "/api/v1/plans",
        headers=_hdr("planner", ws_id),
        json={"name": "July Bharat Electrical Approved Plan", "budget_minor": 50000000},
    )
    assert plan2_resp.status_code == 201, plan2_resp.text
    plan2 = plan2_resp.json()["plan"]
    assert all(ln["status_flag"] != "blocked_missing_cost" for ln in plan2["lines"])

    sub2 = client.post(
        f"/api/v1/plans/{plan2['id']}/submit",
        headers=_hdr("planner", ws_id),
        json={"expected_version": plan2["version"]},
    )
    assert sub2.status_code == 200, sub2.text

    app2 = client.post(
        f"/api/v1/plans/{plan2['id']}/approve",
        headers=_hdr("approver", ws_id),
        json={"expected_version": sub2.json()["plan"]["version"], "comment": "All costs verified"},
    )
    assert app2.status_code == 200, app2.text
    assert app2.json()["plan"]["status"] == "approved"

    # 8. Export CSV, XLSX, PDF and verify leading zero SKU '00412' & format integrity
    exp_csv = client.post(
        "/api/v1/exports",
        headers=_hdr("planner", ws_id),
        json={"export_type": "csv", "resource_type": "plan", "resource_id": plan2["id"]},
    )
    assert exp_csv.status_code == 200, exp_csv.text
    dl_csv = client.get(exp_csv.json()["download_url"], headers=_hdr("planner", ws_id))
    assert dl_csv.status_code == 200
    assert "00412," in dl_csv.text

    exp_xlsx = client.post(
        "/api/v1/exports",
        headers=_hdr("approver", ws_id),
        json={"export_type": "xlsx", "resource_type": "plan", "resource_id": plan2["id"]},
    )
    assert exp_xlsx.status_code == 200, exp_xlsx.text
    dl_xlsx = client.get(exp_xlsx.json()["download_url"], headers=_hdr("approver", ws_id))
    assert dl_xlsx.status_code == 200
    wb_out = openpyxl.load_workbook(io.BytesIO(dl_xlsx.content))
    ws_out = wb_out["Purchase Draft"]
    exported_skus = [str(row[0]) for row in ws_out.iter_rows(min_row=2, values_only=True)]
    assert "00412" in exported_skus

    exp_pdf = client.post(
        "/api/v1/exports",
        headers=_hdr("owner", ws_id),
        json={"export_type": "pdf", "resource_type": "plan", "resource_id": plan2["id"]},
    )
    assert exp_pdf.status_code == 200, exp_pdf.text
    dl_pdf = client.get(exp_pdf.json()["download_url"], headers=_hdr("owner", ws_id))
    assert dl_pdf.status_code == 200
    assert dl_pdf.content.startswith(b"%PDF")
