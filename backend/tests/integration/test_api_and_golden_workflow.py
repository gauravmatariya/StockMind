"""Integration tests covering Golden Cases 15, 16, 19-24, RBAC, ingestion, Shopify, and E2E slice."""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import time
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import openpyxl
import pytest
from alembic.config import Config
from sqlalchemy import func, inspect, select

from alembic import command
from app.core.errors import AppError
from app.core.security import decrypt_secret, encrypt_secret
from app.db.base import Base, utcnow
from app.db.models import (
    Alert,
    AsyncJob,
    ExternalConnection,
    ForecastPrediction,
    ForecastRun,
    OrderLine,
    PlanningRun,
    StockSnapshot,
    SyncCursor,
)
from app.db.session import sanitize_postgres_url
from app.integrations.shopify import (
    build_shopify_graphql_url,
    sync_shopify_connection,
    validate_shopify_domain,
    verify_shopify_webhook_hmac,
)


def _h(user: str, workspace_id: str | None = None, iat: int | None = None) -> dict[str, str]:
    headers = {"X-Test-User": user}
    if workspace_id:
        headers["X-Workspace-Id"] = workspace_id
    if iat is not None:
        headers["X-Test-Iat"] = str(iat)
    return headers


def _bootstrap_workspace_with_roles(client, auth) -> dict[str, Any]:
    """Create a workspace as owner and invite/accept planner, approver, and viewer."""
    r = client.post(
        "/api/v1/workspaces",
        headers=_h("owner"),
        json={
            "name": "Kaveri Retail Distributors",
            "currency": "INR",
            "timezone": "Asia/Kolkata",
            "review_interval_days": 7,
            "default_unit": "pack",
            "first_location_code": "BLR-WH1",
            "first_location_name": "Bengaluru Central",
        },
    )
    assert r.status_code == 201, r.text
    ws_id = r.json()["workspace"]["id"]

    role_ids: dict[str, str] = {"workspace_id": ws_id}
    for user_key, role in [("planner", "planner"), ("approver", "approver"), ("viewer", "viewer")]:
        email = auth.users[user_key]["email"]
        inv = client.post(
            f"/api/v1/workspaces/{ws_id}/invites",
            headers=_h("owner"),
            json={"email": email, "role": role, "can_export": False, "expires_in_hours": 24},
        )
        assert inv.status_code == 201, inv.text
        token = inv.json()["accept_token"]
        acc = client.post(
            "/api/v1/invites/accept",
            headers=_h(user_key),
            json={"token": token},
        )
        assert acc.status_code == 200, acc.text
        assert acc.json()["role"] == role

    members_resp = client.get(f"/api/v1/workspaces/{ws_id}/members", headers=_h("owner"))
    assert members_resp.status_code == 200
    for m in members_resp.json()["members"]:
        role_ids[f"{m['role']}_member_id"] = m["id"]
    return role_ids


def _upload_preview_commit(
    client,
    *,
    user: str,
    ws_id: str,
    dataset_type: str,
    filename: str,
    content: bytes,
    date_pref: str | None = None,
    idem_key: str | None = None,
) -> dict[str, Any]:
    up = client.post(
        "/api/v1/imports",
        headers=_h(user, ws_id),
        data={"dataset_type": dataset_type},
        files={"file": (filename, content, "application/octet-stream")},
    )
    assert up.status_code == 201, up.text
    batch_id = up.json()["batch_id"]
    prev = client.post(
        f"/api/v1/imports/{batch_id}/preview",
        headers=_h(user, ws_id),
        json={"date_format_preference": date_pref},
    )
    assert prev.status_code == 200, prev.text
    commit = client.post(
        f"/api/v1/imports/{batch_id}/commit",
        headers=_h(user, ws_id),
        json={"idempotency_key": idem_key or f"idem-{batch_id}"},
    )
    assert commit.status_code == 200, commit.text
    return {"upload": up.json(), "preview": prev.json(), "commit": commit.json()}


# ---------------------------------------------------------------------------
# 1. URL Sanitization, Alembic Migrations & Health
# ---------------------------------------------------------------------------


def test_postgres_url_sanitization_and_alembic_cycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    raw = "postgres://postgres.abc:pass123@aws-0-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require&supa=base-pooler.x&pgbouncer=true"
    cleaned = sanitize_postgres_url(raw)
    assert cleaned.startswith("postgresql+psycopg://")
    assert "supa=" not in cleaned
    assert "pgbouncer=" not in cleaned
    assert "sslmode=require" in cleaned

    mig_db = tmp_path / "alembic_check.db"
    monkeypatch.setenv("TEST_DATABASE_URL", f"sqlite+pysqlite:///{mig_db.as_posix()}")
    backend_dir = Path(__file__).resolve().parents[2]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite+pysqlite:///{mig_db.as_posix()}")

    command.upgrade(cfg, "head")
    from sqlalchemy import create_engine

    e = create_engine(f"sqlite+pysqlite:///{mig_db.as_posix()}")
    insp = inspect(e)
    created_tables = set(insp.get_table_names()) - {"alembic_version"}
    assert created_tables == set(Base.metadata.tables.keys())
    assert len(created_tables) == 36
    e.dispose()

    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


def test_health_ready_and_error_envelope_no_secret_leak(isolated_app) -> None:
    client = isolated_app["client"]
    r_health = client.get("/api/v1/health", headers={"X-Request-Id": "req_custom_123"})
    assert r_health.status_code == 200
    assert r_health.json() == {"status": "ok"}
    assert r_health.headers["X-Request-Id"] == "req_custom_123"

    r_ready = client.get("/api/v1/ready")
    assert r_ready.status_code == 200
    assert r_ready.json() == {"status": "ready", "database": "connected"}

    r_unauth = client.get("/api/v1/me")
    assert r_unauth.status_code == 401
    body = r_unauth.json()
    assert set(body.keys()) == {"error"}
    assert body["error"]["code"] == "UNAUTHORIZED"
    assert body["error"]["request_id"].startswith("req_")


# ---------------------------------------------------------------------------
# 2. Sample Mode Isolation
# ---------------------------------------------------------------------------


def test_sample_endpoints_ephemeral_zero_db_mutation(isolated_app) -> None:
    client = isolated_app["client"]
    sf = isolated_app["session_factory"]

    assert client.get("/api/v1/sample/overview").status_code == 200
    assert client.get("/api/v1/sample/inventory").status_code == 200
    assert client.get("/api/v1/sample/inventory/KM-TEA-250/projection").status_code == 200
    assert client.get("/api/v1/sample/forecast-lab").status_code == 200
    assert client.get("/api/v1/sample/suppliers").status_code == 200

    sim = client.post(
        "/api/v1/sample/planner/simulate",
        json={"budget_minor": 18000000, "supplier_delay_days": 3},
    )
    assert sim.status_code == 200
    plan = sim.json()["plan"]
    assert plan["currency"] == "INR"
    assert len(plan["lines"]) >= 25

    exp = client.post("/api/v1/sample/export", json={"export_type": "csv", "budget_inr": 250000})
    assert exp.status_code == 200
    assert "sku,product_name" in exp.text

    with sf() as db:
        assert db.scalar(select(func.count(PlanningRun.id))) == 0
        assert db.scalar(select(func.count(OrderLine.id))) == 0


# ---------------------------------------------------------------------------
# 3. Golden Case 15: History-only upload blocks approval (missing stock/cost)
# ---------------------------------------------------------------------------


def test_golden_case_15_history_only_blocks_approval(isolated_app) -> None:
    client = isolated_app["client"]
    ctx_ids = _bootstrap_workspace_with_roles(client, isolated_app["auth"])
    ws_id = ctx_ids["workspace_id"]

    # Upload ONLY sales_history (no stock snapshot, no supplier costs)
    sales_csv = (
        b"external_line_id,sale_date,sku,location_code,quantity,unit,currency,status\n"
        b"L-1,2026-12-10,00123,BLR-WH1,15,pack,INR,sold\n"
        b"L-2,2026-12-11,00123,BLR-WH1,18,pack,INR,sold\n"
    )
    _upload_preview_commit(
        client,
        user="planner",
        ws_id=ws_id,
        dataset_type="sales_history",
        filename="history_only.csv",
        content=sales_csv,
    )

    ov = client.get("/api/v1/overview", headers=_h("owner", ws_id))
    assert ov.status_code == 200
    readiness = ov.json()["data_readiness"]
    assert readiness["has_sales_history"] is True
    assert readiness["has_stock_snapshot"] is False
    assert readiness["has_supplier_costs"] is False
    assert readiness["can_approve_purchase_plan"] is False
    assert len(readiness["blocking_reasons"]) >= 1

    plan_resp = client.post(
        "/api/v1/plans",
        headers=_h("planner", ws_id),
        json={"name": "History Only Plan"},
    )
    assert plan_resp.status_code == 201
    plan = plan_resp.json()["plan"]
    assert plan["lines"][0]["sku"] == "00123"  # leading zero preserved
    assert plan["lines"][0]["status_flag"] == "blocked_missing_cost"

    sub = client.post(
        f"/api/v1/plans/{plan['id']}/submit",
        headers=_h("planner", ws_id),
        json={"expected_version": plan["version"]},
    )
    assert sub.status_code == 200
    v2 = sub.json()["plan"]["version"]

    app_resp = client.post(
        f"/api/v1/plans/{plan['id']}/approve",
        headers=_h("approver", ws_id),
        json={"expected_version": v2},
    )
    assert app_resp.status_code == 422
    assert app_resp.json()["error"]["code"] in {"VALIDATION_ERROR", "MISSING_PURCHASE_COST"}


# ---------------------------------------------------------------------------
# 4. Golden Case 16 & Ingestion Security Guards (Macros, Bombs, Dates, Indian #, Reversal)
# ---------------------------------------------------------------------------


def test_golden_case_16_duplicate_overlap_and_ingestion_security(isolated_app) -> None:
    client = isolated_app["client"]
    sf = isolated_app["session_factory"]
    ctx_ids = _bootstrap_workspace_with_roles(client, isolated_app["auth"])
    ws_id = ctx_ids["workspace_id"]

    # Reject .xlsm macro extension
    bad_ext = client.post(
        "/api/v1/imports",
        headers=_h("planner", ws_id),
        data={"dataset_type": "sales_history"},
        files={"file": ("evil.xlsm", b"dummy", "application/octet-stream")},
    )
    assert bad_ext.status_code == 422

    # Reject .xlsx containing embedded vbaProject.bin
    macro_buf = io.BytesIO()
    with zipfile.ZipFile(macro_buf, "w") as zf:
        zf.writestr("xl/vbaProject.bin", b"malicious-vba")
    bad_vba = client.post(
        "/api/v1/imports",
        headers=_h("planner", ws_id),
        data={"dataset_type": "sales_history"},
        files={"file": ("macro.xlsx", macro_buf.getvalue(), "application/octet-stream")},
    )
    assert bad_vba.status_code == 422
    assert "vba" in bad_vba.json()["error"]["message"].lower()

    # Upload CSV with ambiguous date 04/07/2026 -> preview pauses with 422 AMBIGUOUS_DATE_FORMAT
    amb_csv = (
        b"external_line_id,sale_date,sku,location_code,quantity,unit,currency,status\n"
        b"A-1,04/07/2026,00123,BLR-WH1,10,pack,INR,sold\n"
    )
    up_amb = client.post(
        "/api/v1/imports",
        headers=_h("planner", ws_id),
        data={"dataset_type": "sales_history"},
        files={"file": ("ambiguous.csv", amb_csv, "application/octet-stream")},
    )
    assert up_amb.status_code == 201
    assert len(up_amb.json()["ambiguous_dates"]) == 1
    amb_batch_id = up_amb.json()["batch_id"]

    paused = client.post(
        f"/api/v1/imports/{amb_batch_id}/preview",
        headers=_h("planner", ws_id),
        json={},
    )
    assert paused.status_code == 422
    assert paused.json()["error"]["code"] == "AMBIGUOUS_DATE_FORMAT"

    confirmed = client.post(
        f"/api/v1/imports/{amb_batch_id}/preview",
        headers=_h("planner", ws_id),
        json={"date_format_preference": "DMY"},
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["accepted_rows"] == 1

    # XLSX upload with Indian grouping, leading zeros, blank quantity (rejected!), unsafe formula (rejected!)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sales"
    ws.append(
        [
            "external_line_id",
            "sale_date",
            "sku",
            "location_code",
            "quantity",
            "unit",
            "unit_price_minor",
            "currency",
            "status",
        ]
    )
    ws.append(["S-1", "2026-12-10", "00123", "BLR-WH1", "1,25,000.50", "pack", "15000", "INR", "sold"])
    ws.append(["S-2", "2026-12-11", "00123", "BLR-WH1", "125,000.50", "pack", "15000", "INR", "sold"])
    ws.append(["S-BLANK", "2026-12-12", "00123", "BLR-WH1", "", "pack", "15000", "INR", "sold"])
    ws.append(["S-EVIL", "2026-12-13", "=CMD|'/C calc'!A0", "BLR-WH1", "5", "pack", "15000", "INR", "sold"])
    xbuf = io.BytesIO()
    wb.save(xbuf)

    res1 = _upload_preview_commit(
        client,
        user="planner",
        ws_id=ws_id,
        dataset_type="sales_history",
        filename="sales_w1.xlsx",
        content=xbuf.getvalue(),
        idem_key="commit-w1",
    )
    assert res1["preview"]["accepted_rows"] == 2
    assert res1["preview"]["rejected_rows"] == 2
    assert res1["commit"]["committed_rows"] == 2

    # Check rejected.csv formula neutralization
    rej = client.get(
        f"/api/v1/imports/{res1['upload']['batch_id']}/rejected.csv",
        headers=_h("planner", ws_id),
    )
    assert rej.status_code == 200
    assert "'=CMD" in rej.text

    # Re-upload overlapping window (Golden Case 16) -> S-1 and S-2 detected as duplicates, 0 new rows added!
    wb2 = openpyxl.Workbook()
    ws2 = wb2.active
    ws2.append(
        [
            "external_line_id",
            "sale_date",
            "sku",
            "location_code",
            "quantity",
            "unit",
            "currency",
            "status",
        ]
    )
    ws2.append(["S-1", "2026-12-10", "00123", "BLR-WH1", "1,25,000.50", "pack", "INR", "sold"])
    ws2.append(["S-2", "2026-12-11", "00123", "BLR-WH1", "125,000.50", "pack", "INR", "sold"])
    ws2.append(["S-3", "2026-12-14", "00123", "BLR-WH1", "10", "pack", "INR", "sold"])
    xbuf2 = io.BytesIO()
    wb2.save(xbuf2)

    res2 = _upload_preview_commit(
        client,
        user="planner",
        ws_id=ws_id,
        dataset_type="sales_history",
        filename="sales_w2_overlap.xlsx",
        content=xbuf2.getvalue(),
        idem_key="commit-w2",
    )
    assert res2["preview"]["duplicate_rows"] == 2
    assert res2["commit"]["committed_rows"] == 1

    with sf() as db:
        total_qty = db.scalar(
            select(func.sum(OrderLine.quantity)).where(OrderLine.org_id == uuid.UUID(ws_id))
        )
        assert Decimal(total_qty) == Decimal("250011.0000")

    # Test import reversal removes only batch 2 rows cleanly
    rev = client.post(
        f"/api/v1/imports/{res2['upload']['batch_id']}/reverse",
        headers=_h("planner", ws_id),
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "reversed"
    with sf() as db:
        total_after_rev = db.scalar(
            select(func.sum(OrderLine.quantity)).where(OrderLine.org_id == uuid.UUID(ws_id))
        )
        assert Decimal(total_after_rev) == Decimal("250001.0000")


# ---------------------------------------------------------------------------
# 5. Golden Cases 19, 20, 21, 22 + Full E2E Vertical Slice + RBAC & Policies
# ---------------------------------------------------------------------------


def test_full_vertical_slice_golden_19_20_21_22_and_rbac(isolated_app) -> None:
    client = isolated_app["client"]
    ctx_ids = _bootstrap_workspace_with_roles(client, isolated_app["auth"])
    ws_id = ctx_ids["workspace_id"]

    # 1. Upload clean products_suppliers catalog and add formula-prefixed product name via API for Golden Case 22 export test
    prod_csv = (
        b"sku,product_name,category,base_unit,currency,supplier_code,supplier_name,"
        b"lead_time_days,purchase_unit,unit_conversion_factor,moq_units,pack_size_units,unit_cost_minor\n"
        b"00123,Assam Gold CTC Tea 250g,Beverages,pack,INR,SUP-NILGIRI,Nilgiri Tea Co.,7,pack,1,12,12,15000\n"
        b"00456,Filter Coffee 500g,Beverages,pack,INR,SUP-NILGIRI,Nilgiri Tea Co.,7,pack,1,6,6,22000\n"
    )
    _upload_preview_commit(
        client,
        user="planner",
        ws_id=ws_id,
        dataset_type="products_suppliers",
        filename="catalog.csv",
        content=prod_csv,
    )
    upd_formula_name = client.post(
        "/api/v1/products",
        headers=_h("planner", ws_id),
        json={
            "sku": "00123",
            "name": "=HYPERLINK(\"http://bad.example\";\"Tea 250g\")",
            "category": "Beverages",
            "base_unit": "pack",
            "supplier_code": "SUP-NILGIRI",
            "moq_units": "12",
            "pack_size_units": "12",
            "unit_cost_minor": 15000,
        },
    )
    assert upd_formula_name.status_code == 201

    # 2. Upload sales_history (21 days) & stock_snapshot & open_pos
    rows_sales = ["external_line_id,sale_date,sku,location_code,quantity,unit,currency,status"]
    base_d = datetime(2026, 12, 1, tzinfo=UTC).date()
    for i in range(20):
        d = (base_d + timedelta(days=i)).isoformat()
        rows_sales.append(f"T-{i},{d},00123,BLR-WH1,15,pack,INR,sold")
        rows_sales.append(f"C-{i},{d},00456,BLR-WH1,8,pack,INR,sold")
    _upload_preview_commit(
        client,
        user="planner",
        ws_id=ws_id,
        dataset_type="sales_history",
        filename="sales.csv",
        content="\n".join(rows_sales).encode("utf-8"),
    )

    snap_csv = (
        b"sku,location_code,as_of_at,physical_on_hand,reserved_units,unavailable_units,unit\n"
        b"00123,BLR-WH1,2026-12-21T02:00:00Z,50,10,5,pack\n"
        b"00456,BLR-WH1,2026-12-21T02:00:00Z,30,0,0,pack\n"
    )
    _upload_preview_commit(
        client,
        user="planner",
        ws_id=ws_id,
        dataset_type="stock_snapshot",
        filename="stock.csv",
        content=snap_csv,
    )

    # 3. Forecast run (202) -> GET /forecasts & /backtests
    fc_resp = client.post(
        "/api/v1/forecasts",
        headers=_h("planner", ws_id),
        json={"cutoff_date": "2026-12-21", "horizon_days": 30, "idempotency_key": "fc-e2e-1"},
    )
    assert fc_resp.status_code == 202
    assert fc_resp.json()["status"] == "completed"
    assert client.get("/api/v1/forecasts", headers=_h("viewer", ws_id)).status_code == 200
    assert client.get("/api/v1/backtests", headers=_h("viewer", ws_id)).status_code == 200

    # 4. Create plan -> RBAC check: viewer cannot create plan (403)
    assert (
        client.post(
            "/api/v1/plans",
            headers=_h("viewer", ws_id),
            json={"name": "Viewer Fail"},
        ).status_code
        == 403
    )
    plan_resp = client.post(
        "/api/v1/plans",
        headers=_h("planner", ws_id),
        json={"name": "W52 Replenishment", "budget_minor": 10000000},
    )
    assert plan_resp.status_code == 201
    plan = plan_resp.json()["plan"]
    plan_id = plan["id"]
    line_id = plan["lines"][0]["id"]

    # 5. Golden Case 20: Optimistic concurrency version check + required override reason
    bad_ver = client.patch(
        f"/api/v1/plans/{plan_id}/lines/{line_id}",
        headers=_h("planner", ws_id),
        json={"expected_version": 99, "override_qty": "144", "override_reason": "Stale test"},
    )
    assert bad_ver.status_code == 409
    assert bad_ver.json()["error"]["code"] == "CONFLICT_VERSION_MISMATCH"

    good_edit = client.patch(
        f"/api/v1/plans/{plan_id}/lines/{line_id}",
        headers=_h("planner", ws_id),
        json={"expected_version": 1, "override_qty": "144", "override_reason": "+Split truck"},
    )
    assert good_edit.status_code == 200
    assert good_edit.json()["plan"]["version"] == 2

    # 6. Scenario simulation on plan
    scen = client.post(
        f"/api/v1/plans/{plan_id}/scenarios",
        headers=_h("planner", ws_id),
        json={"name": "Delay +5d", "budget_minor": 5000000, "supplier_delay_days": 5},
    )
    assert scen.status_code == 201
    assert "diff" in scen.json()

    # 7. Submit & Two-Person Review Enforcement
    sub = client.post(
        f"/api/v1/plans/{plan_id}/submit",
        headers=_h("planner", ws_id),
        json={"expected_version": 2, "comment": "Ready for review"},
    )
    assert sub.status_code == 200
    assert sub.json()["plan"]["version"] == 3
    assert sub.json()["plan"]["status"] == "in_review"

    # Planner cannot approve (403 FORBIDDEN_ROLE)
    assert (
        client.post(
            f"/api/v1/plans/{plan_id}/approve",
            headers=_h("planner", ws_id),
            json={"expected_version": 3},
        ).status_code
        == 403
    )

    # Approver approves (version 3 -> 4)
    app_ok = client.post(
        f"/api/v1/plans/{plan_id}/approve",
        headers=_h("approver", ws_id),
        json={"expected_version": 3, "comment": "Approved for PO"},
    )
    assert app_ok.status_code == 200
    approved_plan = app_ok.json()["plan"]
    assert approved_plan["status"] == "approved"
    assert approved_plan["version"] == 4

    # 8. Golden Case 19: Viewer denied export (403 FORBIDDEN_EXPORT) & cross-tenant denied (403 TENANT_ACCESS_DENIED)
    v_exp = client.post(
        "/api/v1/exports",
        headers=_h("viewer", ws_id),
        json={"export_type": "csv", "resource_type": "plan", "resource_id": plan_id},
    )
    assert v_exp.status_code == 403
    assert v_exp.json()["error"]["code"] == "FORBIDDEN_EXPORT"

    outsider_overview = client.get("/api/v1/overview", headers=_h("outsider", ws_id))
    assert outsider_overview.status_code == 403
    assert outsider_overview.json()["error"]["code"] == "TENANT_ACCESS_DENIED"

    # Grant viewer can_export=true -> viewer CAN export
    grant = client.patch(
        f"/api/v1/workspaces/{ws_id}/members/{ctx_ids['viewer_member_id']}",
        headers=_h("owner"),
        json={"can_export": True},
    )
    assert grant.status_code == 200

    # 9. Golden Case 22: CSV, XLSX, PDF exports neutralize formula strings while keeping XLSX numbers numeric
    exp_csv = client.post(
        "/api/v1/exports",
        headers=_h("viewer", ws_id),
        json={"export_type": "csv", "resource_type": "plan", "resource_id": plan_id},
    )
    assert exp_csv.status_code == 200
    dl_csv = client.get(exp_csv.json()["download_url"], headers=_h("viewer", ws_id))
    assert dl_csv.status_code == 200
    assert "'=HYPERLINK" in dl_csv.text
    assert "'+Split truck" in dl_csv.text

    exp_xlsx = client.post(
        "/api/v1/exports",
        headers=_h("owner", ws_id),
        json={"export_type": "xlsx", "resource_type": "plan", "resource_id": plan_id},
    )
    assert exp_xlsx.status_code == 200
    dl_xlsx = client.get(exp_xlsx.json()["download_url"], headers=_h("owner", ws_id))
    assert dl_xlsx.status_code == 200
    wb_out = openpyxl.load_workbook(io.BytesIO(dl_xlsx.content))
    ws_out = wb_out["Purchase Draft"]
    assert str(ws_out["B2"].value).startswith("'=HYPERLINK")
    assert str(ws_out["J2"].value).startswith("'+Split truck")
    # Numeric cells strictly int/float (not str!)
    assert isinstance(ws_out["H2"].value, (int, float))
    assert isinstance(ws_out["N2"].value, (int, float))

    exp_pdf = client.post(
        "/api/v1/exports",
        headers=_h("owner", ws_id),
        json={"export_type": "pdf", "resource_type": "plan", "resource_id": plan_id},
    )
    assert exp_pdf.status_code == 200
    dl_pdf = client.get(exp_pdf.json()["download_url"], headers=_h("owner", ws_id))
    assert dl_pdf.status_code == 200
    assert dl_pdf.content.startswith(b"%PDF")

    # 10. Golden Case 21: Stock mutation marks approved plan STALE while preserving historical approval
    stk_mut = client.post(
        "/api/v1/stock",
        headers=_h("planner", ws_id),
        json={"sku": "00123", "location_code": "BLR-WH1", "physical_on_hand": "15"},
    )
    assert stk_mut.status_code == 201
    assert plan_id in stk_mut.json()["plans_marked_stale"]

    plan_after = client.get(f"/api/v1/plans/{plan_id}", headers=_h("owner", ws_id)).json()
    assert plan_after["status"] == "stale"
    assert plan_after["stale_reason"] is not None
    decisions = [d["decision"] for d in plan_after["review_decisions"]]
    assert "approved" in decisions
    assert "marked_stale" in decisions
    assert plan_after["lines"][0]["override_qty"] == "144.0000"

    # Trying to approve stale plan directly is blocked with 409 STALE_APPROVAL_REQUIRED
    stale_app = client.post(
        f"/api/v1/plans/{plan_id}/approve",
        headers=_h("approver", ws_id),
        json={"expected_version": plan_after["version"]},
    )
    assert stale_app.status_code == 409
    assert stale_app.json()["error"]["code"] == "STALE_APPROVAL_REQUIRED"

    # Audit & Case-Study Report
    assert client.get("/api/v1/audit", headers=_h("owner", ws_id)).status_code == 200
    assert client.get("/api/v1/reports/case-study", headers=_h("owner", ws_id)).status_code == 200


# ---------------------------------------------------------------------------
# 6. Solo Owner Approval vs Two-Person Review, Last-Owner Protection, Invite Expiry, Revocation
# ---------------------------------------------------------------------------


def test_solo_owner_approval_last_owner_invite_expiry_and_revocation(isolated_app) -> None:
    client = isolated_app["client"]
    auth = isolated_app["auth"]
    ctx_ids = _bootstrap_workspace_with_roles(client, auth)
    ws_id = ctx_ids["workspace_id"]

    # Seed minimal SKU + stock + cost so approval readiness passes
    _upload_preview_commit(
        client,
        user="owner",
        ws_id=ws_id,
        dataset_type="products_suppliers",
        filename="p.csv",
        content=(
            b"sku,product_name,base_unit,currency,supplier_code,supplier_name,unit_cost_minor\n"
            b"SKU-1,Item One,pack,INR,SUP-1,Sup One,10000\n"
        ),
    )
    _upload_preview_commit(
        client,
        user="owner",
        ws_id=ws_id,
        dataset_type="sales_history",
        filename="s.csv",
        content=(
            b"external_line_id,sale_date,sku,location_code,quantity,unit,currency\n"
            b"E-1,2026-12-20,SKU-1,BLR-WH1,10,pack,INR\n"
        ),
    )
    _upload_preview_commit(
        client,
        user="owner",
        ws_id=ws_id,
        dataset_type="stock_snapshot",
        filename="k.csv",
        content=(
            b"sku,location_code,as_of_at,physical_on_hand\n"
            b"SKU-1,BLR-WH1,2026-12-21T02:00:00Z,5\n"
        ),
    )

    p = client.post(
        "/api/v1/plans",
        headers=_h("owner", ws_id),
        json={"name": "Owner Plan"},
    ).json()["plan"]
    client.post(
        f"/api/v1/plans/{p['id']}/submit",
        headers=_h("owner", ws_id),
        json={"expected_version": 1},
    )

    # With two_person_review=True, owner CANNOT self-approve
    deny_self = client.post(
        f"/api/v1/plans/{p['id']}/approve",
        headers=_h("owner", ws_id),
        json={"expected_version": 2},
    )
    assert deny_self.status_code == 403
    assert deny_self.json()["error"]["code"] == "TWO_PERSON_REVIEW_REQUIRED"

    # Toggle two_person_review=False -> solo owner approval allowed and logged
    client.patch(
        f"/api/v1/workspaces/{ws_id}",
        headers=_h("owner"),
        json={"two_person_review": False, "allow_solo_owner_approval": True},
    )
    allow_self = client.post(
        f"/api/v1/plans/{p['id']}/approve",
        headers=_h("owner", ws_id),
        json={"expected_version": 2},
    )
    assert allow_self.status_code == 200
    assert any(
        d["policy_rule"] == "solo_owner_approval"
        for d in allow_self.json()["plan"]["review_decisions"]
    )

    # Last-owner protection: cannot demote or delete the only active owner
    demote_last = client.patch(
        f"/api/v1/workspaces/{ws_id}/members/{ctx_ids['owner_member_id']}",
        headers=_h("owner"),
        json={"role": "planner"},
    )
    assert demote_last.status_code == 409
    assert demote_last.json()["error"]["code"] == "LAST_OWNER_PROTECTED"

    del_last = client.delete(
        f"/api/v1/workspaces/{ws_id}/members/{ctx_ids['owner_member_id']}",
        headers=_h("owner"),
    )
    assert del_last.status_code == 409
    assert del_last.json()["error"]["code"] == "LAST_OWNER_PROTECTED"

    # Member removal immediately invalidates removed member's old JWT iat -> 401 TOKEN_REVOKED
    del_viewer = client.delete(
        f"/api/v1/workspaces/{ws_id}/members/{ctx_ids['viewer_member_id']}",
        headers=_h("owner"),
    )
    assert del_viewer.status_code == 200
    old_viewer = client.get("/api/v1/overview", headers=_h("viewer", ws_id))
    assert old_viewer.status_code == 401
    assert old_viewer.json()["error"]["code"] == "TOKEN_REVOKED"

    # Fresh token issued after removal gets 403 TENANT_ACCESS_DENIED on that workspace
    fresh_viewer = client.get(
        "/api/v1/overview",
        headers=_h("viewer", ws_id, iat=int(time.time()) + 5),
    )
    assert fresh_viewer.status_code == 403
    assert fresh_viewer.json()["error"]["code"] == "TENANT_ACCESS_DENIED"

    # Session revoke-sessions invalidates owner's current iat
    rev_resp = client.post("/api/v1/me/revoke-sessions", headers=_h("owner"))
    assert rev_resp.status_code == 200
    stale_owner = client.get("/api/v1/me", headers=_h("owner"))
    assert stale_owner.status_code == 401
    assert stale_owner.json()["error"]["code"] == "TOKEN_REVOKED"

    # Expired invitation rejected
    fresh_iat = int(time.time()) + 5
    inv = client.post(
        f"/api/v1/workspaces/{ws_id}/invites",
        headers=_h("owner", iat=fresh_iat),
        json={"email": "outsider@other.in", "role": "planner", "expires_in_hours": 1},
    )
    assert inv.status_code == 201
    inv_id = uuid.UUID(inv.json()["invitation_id"])
    raw_tok = inv.json()["accept_token"]

    from app.db.models import Invitation

    with isolated_app["session_factory"]() as db:
        rec = db.get(Invitation, inv_id)
        assert rec is not None
        rec.expires_at = utcnow() - timedelta(minutes=5)
        db.commit()

    exp_acc = client.post(
        "/api/v1/invites/accept",
        headers=_h("outsider"),
        json={"token": raw_tok},
    )
    assert exp_acc.status_code == 422
    assert exp_acc.json()["error"]["code"] == "INVITATION_EXPIRED"


# ---------------------------------------------------------------------------
# 7. Golden Case 23: Durable Async Job Crash Recovery & Resume
# ---------------------------------------------------------------------------


def test_golden_case_23_durable_job_crash_resume_no_duplicates(isolated_app) -> None:
    client = isolated_app["client"]
    sf = isolated_app["session_factory"]
    ctx_ids = _bootstrap_workspace_with_roles(client, isolated_app["auth"])
    ws_id = ctx_ids["workspace_id"]
    ws_uuid = uuid.UUID(ws_id)

    # Seed 3 SKUs with sales history
    sales_rows = ["external_line_id,sale_date,sku,location_code,quantity,unit,currency"]
    for idx, sku in enumerate(["J-SKU-1", "J-SKU-2", "J-SKU-3"]):
        for d_off in range(10):
            d_str = (datetime(2026, 12, 10, tzinfo=UTC).date() + timedelta(days=d_off)).isoformat()
            sales_rows.append(f"{sku}-{d_off},{d_str},{sku},BLR-WH1,{10 + idx},pack,INR")
    _upload_preview_commit(
        client,
        user="planner",
        ws_id=ws_id,
        dataset_type="sales_history",
        filename="job_sales.csv",
        content="\n".join(sales_rows).encode(),
    )

    # Run complete forecast once to establish baseline, then simulate crashed mid-run job at cursor_offset=1
    with sf() as db:
        from app.api.domain_bridge import _load_sku_location_pairs, persist_sku_forecast_chunk
        from app.db.models import Organisation

        org = db.get(Organisation, ws_uuid)
        assert org is not None
        pairs = _load_sku_location_pairs(db, org)
        assert len(pairs) == 3

        job = AsyncJob(
            org_id=ws_uuid,
            job_type="forecast_run",
            status="failed",
            idempotency_key="crash-recovery-key",
            lease_owner=None,
            lease_expires_at=utcnow() - timedelta(minutes=10),
            cursor_offset=1,
            total_items=3,
            progress_pct=33,
            payload_json={"cutoff_date": "2026-12-21", "horizon_days": 14, "granularity": "daily"},
            error_message="Simulated worker OOM after chunk 1",
        )
        db.add(job)
        db.flush()

        run = ForecastRun(
            org_id=ws_uuid,
            job_id=job.id,
            cutoff_date=datetime(2026, 12, 21, tzinfo=UTC).date(),
            horizon_days=14,
            granularity="daily",
            data_version="sha256:test",
            random_seed=42,
            status="failed",
        )
        db.add(run)
        db.flush()

        # Persist ONLY the first SKU (offset 0..1) before simulated crash
        persist_sku_forecast_chunk(db, org=org, run=run, pairs_chunk=pairs[:1])
        db.commit()
        job_id = str(job.id)
        run_id = run.id

    res = client.post(f"/api/v1/jobs/{job_id}/resume", headers=_h("planner", ws_id))
    assert res.status_code == 200, res.text
    job_data = res.json()
    assert job_data["status"] == "completed"
    assert job_data["progress_pct"] == 100
    assert job_data["cursor_offset"] == 3

    # Verify zero duplicates: exactly 3 SKUs * 14 days = 42 forecast prediction rows
    with sf() as db:
        pred_count = db.scalar(
            select(func.count(ForecastPrediction.id)).where(ForecastPrediction.run_id == run_id)
        )
        assert pred_count == 3 * 14

    # Idempotent resume on completed job stays completed without duplicating
    res2 = client.post(f"/api/v1/jobs/{job_id}/resume", headers=_h("planner", ws_id))
    assert res2.status_code == 200
    with sf() as db:
        assert (
            db.scalar(
                select(func.count(ForecastPrediction.id)).where(ForecastPrediction.run_id == run_id)
            )
            == 42
        )


# ---------------------------------------------------------------------------
# 8. Golden Case 24: Shopify SSRF, Encrypted Token, Pagination, Throttle, 429, 401 Expiry
# ---------------------------------------------------------------------------


def test_golden_case_24_shopify_ssrf_pagination_429_and_401_cursor_preservation(
    isolated_app,
) -> None:
    client = isolated_app["client"]
    sf = isolated_app["session_factory"]
    ctx_ids = _bootstrap_workspace_with_roles(client, isolated_app["auth"])
    ws_id = ctx_ids["workspace_id"]
    ws_uuid = uuid.UUID(ws_id)

    # Without credentials -> GET /integrations shows connection_required & connect returns 422
    integ = client.get("/api/v1/integrations", headers=_h("owner", ws_id))
    assert integ.status_code == 200
    assert integ.json()["integrations"][0]["status"] == "connection_required"

    conn_missing = client.post(
        "/api/v1/integrations/shopify/connect",
        headers=_h("owner", ws_id),
        json={"shop_domain": "kaveri-mart.myshopify.com"},
    )
    assert conn_missing.status_code == 422
    assert conn_missing.json()["error"]["code"] == "CONNECTION_REQUIRED_CREDENTIALS"

    # SSRF validation rejects IPs, localhost, HTTP, arbitrary domains, redirects/ports
    for bad_host in (
        "http://kaveri-mart.myshopify.com",
        "127.0.0.1",
        "169.254.169.254",
        "localhost",
        "evil.com",
        "kaveri-mart.myshopify.com.evil.com",
        "kaveri-mart.myshopify.com:8080",
        "user@kaveri-mart.myshopify.com",
    ):
        with pytest.raises(AppError):
            validate_shopify_domain(bad_host)

    assert build_shopify_graphql_url("kaveri-mart.myshopify.com", "2026-07") == (
        "https://kaveri-mart.myshopify.com/admin/api/2026-07/graphql.json"
    )

    # Seed connected Shopify ExternalConnection with Fernet-encrypted token
    plaintext_tok = "shpat_test_secret_token_do_not_expose"
    encrypted_tok = encrypt_secret(plaintext_tok)
    assert plaintext_tok not in encrypted_tok
    assert decrypt_secret(encrypted_tok) == plaintext_tok

    with sf() as db:
        conn = ExternalConnection(
            org_id=ws_uuid,
            provider="shopify",
            shop_domain="kaveri-mart.myshopify.com",
            status="connected",
            encrypted_access_token=encrypted_tok,
            scopes="read_products,read_orders,read_inventory,read_locations",
        )
        db.add(conn)
        db.commit()
        conn_id = conn.id

    # Synthetic GraphQL transport: page 1 (429 then page 1 with low throttle) -> page 2 -> inventory
    call_log: list[str] = []
    sleeps: list[float] = []
    state = {"order_calls": 0}

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        call_log.append(str(request.url))
        body_text = request.content.decode("utf-8")
        if "SyncOrders" in body_text:
            state["order_calls"] += 1
            if state["order_calls"] == 1:
                return httpx.Response(429, headers={"Retry-After": "0.05"})
            if state["order_calls"] == 2:
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "orders": {
                                "pageInfo": {"hasNextPage": True, "endCursor": "CUR-PAGE-1"},
                                "nodes": [
                                    {
                                        "id": "gid://shopify/Order/101",
                                        "name": "#1001",
                                        "createdAt": "2026-12-20T10:00:00Z",
                                        "cancelledAt": None,
                                        "updatedAt": "2026-12-20T10:00:00Z",
                                        "currencyCode": "INR",
                                        "fulfillments": [
                                            {"location": {"legacyResourceId": "901", "name": "BLR"}}
                                        ],
                                        "lineItems": {
                                            "nodes": [
                                                {
                                                    "id": "gid://shopify/LineItem/501",
                                                    "sku": "SHP-TEA-1",
                                                    "quantity": 5,
                                                    "originalUnitPriceSet": {
                                                        "shopMoney": {"amount": "150.00", "currencyCode": "INR"}
                                                    },
                                                }
                                            ]
                                        },
                                    }
                                ],
                            }
                        },
                        "extensions": {
                            "cost": {
                                "throttleStatus": {
                                    "maximumAvailable": 2000,
                                    "currentlyAvailable": 100,
                                    "restoreRate": 100,
                                }
                            }
                        },
                    },
                )
            return httpx.Response(
                200,
                json={
                    "data": {
                        "orders": {
                            "pageInfo": {"hasNextPage": False, "endCursor": "CUR-PAGE-2"},
                            "nodes": [],
                        }
                    },
                    "extensions": {
                        "cost": {
                            "throttleStatus": {
                                "maximumAvailable": 2000,
                                "currentlyAvailable": 1800,
                                "restoreRate": 100,
                            }
                        }
                    },
                },
            )

        return httpx.Response(
            200,
            json={
                "data": {
                    "inventoryItems": {
                        "pageInfo": {"hasNextPage": False, "endCursor": "INV-CUR-1"},
                        "nodes": [
                            {
                                "id": "gid://shopify/InventoryItem/777",
                                "sku": "SHP-TEA-1",
                                "variant": {
                                    "displayName": "Default",
                                    "product": {"title": "Shopify Tea", "productType": "Beverages", "status": "ACTIVE"},
                                },
                                "inventoryLevels": {
                                    "nodes": [
                                        {
                                            "updatedAt": "2026-12-21T02:00:00Z",
                                            "location": {"legacyResourceId": "901", "name": "BLR"},
                                            "quantities": [
                                                {"name": "on_hand", "quantity": 40},
                                                {"name": "committed", "quantity": 5},
                                                {"name": "unavailable", "quantity": 2},
                                            ],
                                        }
                                    ]
                                },
                            }
                        ],
                    }
                }
            },
        )

    mock_http = httpx.Client(transport=httpx.MockTransport(_mock_handler))
    with sf() as db:
        from app.db.models import Organisation, Profile

        org = db.get(Organisation, ws_uuid)
        actor = db.scalar(select(Profile).where(Profile.email == "owner@kaveri.in"))
        assert org is not None and actor is not None
        sync_res = sync_shopify_connection(
            db,
            org=org,
            actor=actor,
            connection_id=conn_id,
            http_client=mock_http,
            sleep_fn=sleeps.append,
        )
        assert sync_res["orders_synced"] == 1
        assert sync_res["snapshots_synced"] == 1
        assert len(sleeps) >= 2  # both 429 retry + leaky-bucket throttle sleep occurred

    # Now simulate HTTP 401 token expiry on subsequent sync -> Golden Case 24!
    def _expired_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"errors": "Invalid API key or access token"})

    expired_http = httpx.Client(transport=httpx.MockTransport(_expired_handler))
    with sf() as db:
        from app.db.models import Organisation, Profile

        org = db.get(Organisation, ws_uuid)
        actor = db.scalar(select(Profile).where(Profile.email == "owner@kaveri.in"))
        assert org is not None and actor is not None
        with pytest.raises(AppError) as exc_info:
            sync_shopify_connection(
                db,
                org=org,
                actor=actor,
                connection_id=conn_id,
                http_client=expired_http,
                sleep_fn=sleeps.append,
            )
        assert getattr(exc_info.value, "code", "") == "TOKEN_EXPIRED"

        # Verify connection marked token_expired, last cursor & snapshot PRESERVED!
        fresh_conn = db.get(ExternalConnection, conn_id)
        assert fresh_conn is not None
        assert fresh_conn.status == "token_expired"
        cur = db.scalar(
            select(SyncCursor).where(
                SyncCursor.connection_id == conn_id, SyncCursor.resource_name == "orders"
            )
        )
        assert cur is not None
        assert cur.cursor_value == "CUR-PAGE-2"
        snaps = db.scalar(select(func.count(StockSnapshot.id)).where(StockSnapshot.org_id == ws_uuid))
        assert snaps == 1
        tok_alert = db.scalar(
            select(Alert).where(Alert.org_id == ws_uuid, Alert.alert_type == "token_expired")
        )
        assert tok_alert is not None

    # Webhook HMAC verification
    raw_wh = b'{"id": 12345}'
    secret = "wh_secret_abc"
    sig = base64.b64encode(hmac.new(secret.encode(), raw_wh, hashlib.sha256).digest()).decode()
    assert verify_shopify_webhook_hmac(raw_wh, sig, secret) is True
    assert verify_shopify_webhook_hmac(raw_wh, "bad-sig", secret) is False

    # Disconnect clears encrypted token
    disc = client.post(f"/api/v1/integrations/{conn_id}/disconnect", headers=_h("owner", ws_id))
    assert disc.status_code == 200
    with sf() as db:
        c_after = db.get(ExternalConnection, conn_id)
        assert c_after is not None
        assert c_after.status == "disconnected"
        assert c_after.encrypted_access_token is None
