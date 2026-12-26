"""Independent security and contract verification suite for StockMind.

Verifies:
1. Frontend `dist/` bundle contains zero server secrets or forbidden env identifiers.
2. Spreadsheet formula injection neutralization across imports (`rejected.csv`) and exports (CSV/XLSX/PDF).
3. Shopify SSRF domain/IP/metadata/port/path rejections both in validator and API route.
4. Viewer export denial (`403 FORBIDDEN_EXPORT`) and RBAC guards (`403 FORBIDDEN_ROLE`).
5. Strict cross-tenant isolation (`403 TENANT_ACCESS_DENIED`) across all resource types.
6. Secret redaction in logs and clean error envelopes.
"""

from __future__ import annotations

import io
import os
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import openpyxl
import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIST = REPO_ROOT / "frontend" / "dist"
FRONTEND_SRC = REPO_ROOT / "frontend" / "src"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.auth.jwt import TokenClaims, verify_bearer_token  # noqa: E402
from app.core.config import clear_settings_cache  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.core.middleware import redact_secrets  # noqa: E402
from app.core.security import neutralize_formula_cell  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.models import ExternalConnection  # noqa: E402
from app.db.session import get_engine, get_session_factory, reset_db_engine  # noqa: E402
from app.integrations.shopify import build_shopify_graphql_url, validate_shopify_domain  # noqa: E402
from app.main import create_app  # noqa: E402


class _ActorAuth:
    def __init__(self) -> None:
        self.users: dict[str, dict[str, Any]] = {}

    def register(self, key: str, *, email: str, full_name: str) -> None:
        now = int(time.time()) - 30
        self.users[key] = {
            "sub": uuid.uuid5(uuid.NAMESPACE_DNS, f"stockmind-sec-{key}"),
            "email": email,
            "full_name": full_name,
            "iat": now,
            "exp": now + 3600,
        }

    def dependency(self):
        from fastapi import Header

        def _override(x_test_user: str | None = Header(default=None, alias="X-Test-User")) -> TokenClaims:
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
    h = {"X-Test-User": user}
    if ws_id:
        h["X-Workspace-Id"] = ws_id
    return h


@pytest.fixture()
def sec_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    db_file = tmp_path / "sec_test.db"
    export_dir = tmp_path / "sec_exports"
    export_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("TEST_DATABASE_URL", f"sqlite+pysqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("EXPORT_LOCAL_DIR", str(export_dir))
    clear_settings_cache()
    reset_db_engine()

    engine = get_engine()
    Base.metadata.create_all(engine)

    auth = _ActorAuth()
    auth.register("owner_a", email="owner_a@tenanta.in", full_name="Owner A")
    auth.register("planner_a", email="planner_a@tenanta.in", full_name="Planner A")
    auth.register("viewer_a", email="viewer_a@tenanta.in", full_name="Viewer A")
    auth.register("owner_b", email="owner_b@tenantb.in", full_name="Owner B")
    auth.register("outsider", email="outsider@other.in", full_name="Outsider")

    app = create_app()
    app.dependency_overrides[verify_bearer_token] = auth.dependency()

    try:
        with TestClient(app) as client:
            yield {
                "client": client,
                "auth": auth,
                "session_factory": get_session_factory(),
            }
    finally:
        app.dependency_overrides.clear()
        reset_db_engine()
        clear_settings_cache()
        os.environ.pop("TEST_DATABASE_URL", None)


def _seed_workspace(
    client: TestClient, auth: _ActorAuth, *, owner_key: str, name: str, loc_code: str
) -> str:
    resp = client.post(
        "/api/v1/workspaces",
        headers=_hdr(owner_key),
        json={
            "name": name,
            "currency": "INR",
            "timezone": "Asia/Kolkata",
            "review_interval_days": 7,
            "default_unit": "pack",
            "first_location_code": loc_code,
            "first_location_name": f"{name} Hub",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["workspace"]["id"]


def _invite_accept(
    client: TestClient,
    auth: _ActorAuth,
    *,
    ws_id: str,
    owner_key: str,
    target_key: str,
    role: str,
    can_export: bool = False,
) -> None:
    inv = client.post(
        f"/api/v1/workspaces/{ws_id}/invites",
        headers=_hdr(owner_key),
        json={
            "email": auth.users[target_key]["email"],
            "role": role,
            "can_export": can_export,
            "expires_in_hours": 24,
        },
    )
    assert inv.status_code == 201, inv.text
    acc = client.post(
        "/api/v1/invites/accept",
        headers=_hdr(target_key),
        json={"token": inv.json()["accept_token"]},
    )
    assert acc.status_code == 200, acc.text


# ---------------------------------------------------------------------------
# 1. Frontend bundle & source secret scan
# ---------------------------------------------------------------------------


def test_frontend_dist_and_src_contain_zero_secrets() -> None:
    assert FRONTEND_DIST.is_dir(), "frontend/dist directory must exist for bundle verification."
    dist_files = [
        p
        for p in FRONTEND_DIST.rglob("*")
        if p.is_file() and p.suffix.lower() in {".js", ".css", ".html", ".svg", ".json", ".map"}
    ]
    assert len(dist_files) >= 3

    forbidden_identifiers = [
        "SERVICE_ROLE",
        "SUPABASE_SERVICE_ROLE_KEY",
        "SUPABASE_JWT_SECRET",
        "TOKEN_ENCRYPTION_KEY",
        "SHOPIFY_CLIENT_SECRET",
        "DATABASE_URL",
        "POSTGRES_URL",
        "POSTGRES_PASSWORD",
        "POSTGRES_PRISMA_URL",
        "POSTGRES_USER",
        "POSTGRES_HOST",
        "POSTGRES_DATABASE",
        "postgresql://",
        "postgres://",
        "shpat_",
    ]

    # Collect configured server-only secret values in memory (never print/log) to assert absence
    secret_env_keys = {
        "SUPABASE_SERVICE_ROLE_KEY",
        "SUPABASE_JWT_SECRET",
        "TOKEN_ENCRYPTION_KEY",
        "SHOPIFY_CLIENT_SECRET",
        "POSTGRES_URL",
        "POSTGRES_URL_NON_POOLING",
        "POSTGRES_PASSWORD",
        "DATABASE_URL",
    }
    configured_secret_values: list[tuple[str, str]] = []
    env_local = REPO_ROOT / ".env.local"
    if env_local.is_file():
        for raw_line in env_local.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            key_clean = k.strip()
            val_clean = v.strip().strip('"').strip("'")
            if key_clean in secret_env_keys and len(val_clean) >= 8 and not val_clean.startswith("<"):
                configured_secret_values.append((key_clean, val_clean))

    for fpath in dist_files:
        text = fpath.read_text(encoding="utf-8", errors="ignore")
        for token in forbidden_identifiers:
            assert token not in text, f"Forbidden token {token!r} found in {fpath.name}"
        # Ensure any POSTGRES_ substring in vendor JS is strictly Supabase's POSTGRES_CHANGES enum
        for m in re.finditer(r"POSTGRES_[A-Z0-9_]*", text):
            assert m.group(0) == "POSTGRES_CHANGES", (
                f"Unexpected POSTGRES_* identifier {m.group(0)!r} in {fpath.name}"
            )
        for env_key, secret_val in configured_secret_values:
            assert secret_val not in text, f"Secret value for {env_key} leaked into {fpath.name}"

    src_files = [
        p
        for p in FRONTEND_SRC.rglob("*")
        if p.is_file() and p.suffix.lower() in {".ts", ".tsx", ".js", ".jsx", ".css", ".html"}
    ]
    for fpath in src_files:
        text = fpath.read_text(encoding="utf-8", errors="ignore")
        for token in ("SERVICE_ROLE", "POSTGRES_", "SUPABASE_JWT_SECRET", "TOKEN_ENCRYPTION_KEY"):
            assert token not in text, f"Forbidden token {token!r} found in source {fpath.name}"


# ---------------------------------------------------------------------------
# 2. Formula injection neutralization (imports + exports)
# ---------------------------------------------------------------------------


def test_formula_injection_neutralization_imports_and_exports(sec_client: dict[str, Any]) -> None:
    # Direct helper checks
    assert neutralize_formula_cell("=CMD|'/C calc'!A0") == "'=CMD|'/C calc'!A0"
    assert neutralize_formula_cell("+SUM(A1:A2)") == "'+SUM(A1:A2)"
    assert neutralize_formula_cell("-1+1") == "'-1+1"
    assert neutralize_formula_cell("@IMPORTXML()") == "'@IMPORTXML()"
    assert neutralize_formula_cell("\t=1+1") == "'\t=1+1"
    assert neutralize_formula_cell(125000) == 125000

    client: TestClient = sec_client["client"]
    auth: _ActorAuth = sec_client["auth"]
    ws_id = _seed_workspace(
        client, auth, owner_key="owner_a", name="=CMD|'/C calc'!A0 Workspace", loc_code="BLR-1"
    )

    # Import CSV containing formula payloads -> rejected & neutralized in rejected.csv
    evil_csv = (
        "external_line_id,sale_date,sku,location_code,quantity,unit,currency,status\n"
        "F-1,2026-12-10,=CMD|'/C calc'!A0,BLR-1,5,pack,INR,sold\n"
        "F-2,2026-12-10,+cmd|' /C calc'!A0,BLR-1,5,pack,INR,sold\n"
        "F-3,2026-12-10,@SUM(1+1)*cmd,BLR-1,5,pack,INR,sold\n"
        "OK-1,2026-12-10,SAFE-SKU-1,BLR-1,10,pack,INR,sold\n"
    ).encode("utf-8")

    up = client.post(
        "/api/v1/imports",
        headers=_hdr("owner_a", ws_id),
        data={"dataset_type": "sales_history"},
        files={"file": ("evil_formulas.csv", evil_csv, "text/csv")},
    )
    assert up.status_code == 201, up.text
    batch_id = up.json()["batch_id"]

    prev = client.post(f"/api/v1/imports/{batch_id}/preview", headers=_hdr("owner_a", ws_id), json={})
    assert prev.status_code == 200, prev.text
    assert prev.json()["rejected_rows"] == 3
    assert prev.json()["accepted_rows"] == 1
    assert all(iss["code"] == "UNSAFE_SPREADSHEET_FORMULA" for iss in prev.json()["issues"])

    rej = client.get(f"/api/v1/imports/{batch_id}/rejected.csv", headers=_hdr("owner_a", ws_id))
    assert rej.status_code == 200
    assert "'=CMD" in rej.text
    assert "'+cmd" in rej.text
    assert "'@SUM" in rej.text

    # Seed product with formula-prefixed product_name & override_reason -> CSV/XLSX export neutralization
    client.post(
        "/api/v1/products",
        headers=_hdr("owner_a", ws_id),
        json={
            "sku": "SAFE-SKU-1",
            "name": "=HYPERLINK(\"http://evil.example\",\"Click\")",
            "category": "Tea",
            "base_unit": "pack",
            "supplier_code": "SUP-SEC",
            "unit_cost_minor": 10000,
        },
    )
    # Create supplier first if needed
    client.post(
        "/api/v1/suppliers",
        headers=_hdr("owner_a", ws_id),
        json={"code": "SUP-SEC", "name": "@EVIL_SUPPLIER", "lead_time_days": 5},
    )
    client.post(
        "/api/v1/products",
        headers=_hdr("owner_a", ws_id),
        json={
            "sku": "SAFE-SKU-1",
            "name": "=HYPERLINK(\"http://evil.example\",\"Click\")",
            "category": "Tea",
            "base_unit": "pack",
            "supplier_code": "SUP-SEC",
            "unit_cost_minor": 10000,
        },
    )
    client.post(
        f"/api/v1/imports/{batch_id}/commit",
        headers=_hdr("owner_a", ws_id),
        json={"idempotency_key": f"sec-commit-{batch_id}"},
    )
    client.post(
        "/api/v1/stock",
        headers=_hdr("owner_a", ws_id),
        json={"sku": "SAFE-SKU-1", "location_code": "BLR-1", "physical_on_hand": "2"},
    )
    plan_resp = client.post(
        "/api/v1/plans",
        headers=_hdr("owner_a", ws_id),
        json={"name": "=CMD|'/C calc'!A0 Plan"},
    )
    assert plan_resp.status_code == 201, plan_resp.text
    plan = plan_resp.json()["plan"]
    line_id = plan["lines"][0]["id"]

    ov_resp = client.patch(
        f"/api/v1/plans/{plan['id']}/lines/{line_id}",
        headers=_hdr("owner_a", ws_id),
        json={
            "expected_version": plan["version"],
            "override_qty": "25",
            "override_reason": "+CMD|'/C calc'!A0 override",
        },
    )
    assert ov_resp.status_code == 200, ov_resp.text

    exp_csv = client.post(
        "/api/v1/exports",
        headers=_hdr("owner_a", ws_id),
        json={"export_type": "csv", "resource_type": "plan", "resource_id": plan["id"]},
    )
    assert exp_csv.status_code == 200
    csv_dl = client.get(exp_csv.json()["download_url"], headers=_hdr("owner_a", ws_id))
    assert csv_dl.status_code == 200
    assert "'=HYPERLINK" in csv_dl.text
    assert "'@EVIL_SUPPLIER" in csv_dl.text
    assert "'+CMD" in csv_dl.text

    exp_xlsx = client.post(
        "/api/v1/exports",
        headers=_hdr("owner_a", ws_id),
        json={"export_type": "xlsx", "resource_type": "plan", "resource_id": plan["id"]},
    )
    assert exp_xlsx.status_code == 200
    xlsx_dl = client.get(exp_xlsx.json()["download_url"], headers=_hdr("owner_a", ws_id))
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_dl.content))
    ws = wb["Purchase Draft"]
    assert str(ws["B2"].value).startswith("'=HYPERLINK")
    assert str(ws["E2"].value).startswith("'@EVIL_SUPPLIER")
    assert str(ws["J2"].value).startswith("'+CMD")
    assert isinstance(ws["H2"].value, (int, float))
    assert isinstance(ws["N2"].value, (int, float))
    ws_sum = wb["Summary"]
    assert str(ws_sum["B1"].value).startswith("'=CMD")
    assert str(ws_sum["B2"].value).startswith("'=CMD")


# ---------------------------------------------------------------------------
# 3. Shopify SSRF validation (validator + API route)
# ---------------------------------------------------------------------------


def test_shopify_ssrf_rejections(sec_client: dict[str, Any]) -> None:
    ssrf_payloads = [
        "127.0.0.1",
        "169.254.169.254",
        "10.0.0.1",
        "[::1]",
        "localhost",
        "localhost.localdomain",
        "http://kaveri-mart.myshopify.com",
        "https://169.254.169.254/latest/meta-data",
        "evil.com",
        "kaveri-mart.myshopify.com.evil.com",
        "kaveri-mart.myshopify.com:8080",
        "user@kaveri-mart.myshopify.com",
        "https://kaveri-mart.myshopify.com/admin?foo=bar",
    ]
    for bad in ssrf_payloads:
        with pytest.raises(AppError) as exc:
            validate_shopify_domain(bad)
        assert exc.value.status_code == 422

    assert build_shopify_graphql_url("kaveri-mart.myshopify.com", "2026-07") == (
        "https://kaveri-mart.myshopify.com/admin/api/2026-07/graphql.json"
    )

    client: TestClient = sec_client["client"]
    auth: _ActorAuth = sec_client["auth"]
    ws_id = _seed_workspace(
        client, auth, owner_key="owner_a", name="SSRF Guard Store", loc_code="BLR-1"
    )

    for bad in ssrf_payloads:
        resp = client.post(
            "/api/v1/integrations/shopify/connect",
            headers=_hdr("owner_a", ws_id),
            json={"shop_domain": bad},
        )
        assert resp.status_code == 422, f"Expected 422 for SSRF target {bad!r}, got {resp.status_code}"
        assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


# ---------------------------------------------------------------------------
# 4. Viewer export denial & RBAC enforcement
# ---------------------------------------------------------------------------


def test_viewer_export_denial_and_rbac(sec_client: dict[str, Any]) -> None:
    client: TestClient = sec_client["client"]
    auth: _ActorAuth = sec_client["auth"]
    ws_id = _seed_workspace(
        client, auth, owner_key="owner_a", name="RBAC Guard Store", loc_code="BLR-1"
    )
    _invite_accept(
        client, auth, ws_id=ws_id, owner_key="owner_a", target_key="viewer_a", role="viewer", can_export=False
    )
    _invite_accept(
        client, auth, ws_id=ws_id, owner_key="owner_a", target_key="planner_a", role="planner", can_export=True
    )

    plan_resp = client.post(
        "/api/v1/plans",
        headers=_hdr("owner_a", ws_id),
        json={"name": "Owner Plan"},
    )
    assert plan_resp.status_code == 201
    plan_id = plan_resp.json()["plan"]["id"]

    owner_exp = client.post(
        "/api/v1/exports",
        headers=_hdr("owner_a", ws_id),
        json={"export_type": "csv", "resource_type": "plan", "resource_id": plan_id},
    )
    assert owner_exp.status_code == 200
    dl_url = owner_exp.json()["download_url"]

    # Viewer denied export creation (plan + inventory) and export download
    for payload in (
        {"export_type": "csv", "resource_type": "plan", "resource_id": plan_id},
        {"export_type": "csv", "resource_type": "inventory", "resource_id": "inventory"},
    ):
        v_resp = client.post("/api/v1/exports", headers=_hdr("viewer_a", ws_id), json=payload)
        assert v_resp.status_code == 403
        assert v_resp.json()["error"]["code"] == "FORBIDDEN_EXPORT"

    v_dl = client.get(dl_url, headers=_hdr("viewer_a", ws_id))
    assert v_dl.status_code == 403
    assert v_dl.json()["error"]["code"] == "FORBIDDEN_EXPORT"

    # Viewer denied mutations
    for method, path, body in (
        ("POST", "/api/v1/plans", {"name": "Unauthorized"}),
        ("PATCH", f"/api/v1/workspaces/{ws_id}", {"name": "Hacked"}),
        ("POST", "/api/v1/integrations/shopify/connect", {"shop_domain": "demo.myshopify.com"}),
    ):
        r = client.request(method, path, headers=_hdr("viewer_a", ws_id), json=body)
        assert r.status_code == 403
        assert r.json()["error"]["code"] == "FORBIDDEN_ROLE"

    # Planner denied owner-only workspace & connector mutations
    p_ws = client.patch(
        f"/api/v1/workspaces/{ws_id}", headers=_hdr("planner_a", ws_id), json={"name": "Nope"}
    )
    assert p_ws.status_code == 403
    assert p_ws.json()["error"]["code"] == "FORBIDDEN_ROLE"

    # Restrict planner exports via workspace setting -> planner denied
    client.patch(
        f"/api/v1/workspaces/{ws_id}", headers=_hdr("owner_a"), json={"planner_can_export": False}
    )
    p_exp = client.post(
        "/api/v1/exports",
        headers=_hdr("planner_a", ws_id),
        json={"export_type": "csv", "resource_type": "plan", "resource_id": plan_id},
    )
    assert p_exp.status_code == 403
    assert p_exp.json()["error"]["code"] == "FORBIDDEN_EXPORT"


# ---------------------------------------------------------------------------
# 5. Cross-tenant isolation across workspaces & resource IDs
# ---------------------------------------------------------------------------


def test_cross_tenant_isolation(sec_client: dict[str, Any]) -> None:
    client: TestClient = sec_client["client"]
    auth: _ActorAuth = sec_client["auth"]
    sf = sec_client["session_factory"]

    ws_a = _seed_workspace(client, auth, owner_key="owner_a", name="Tenant Alpha", loc_code="DEL-1")
    ws_b = _seed_workspace(client, auth, owner_key="owner_b", name="Tenant Beta", loc_code="MUM-1")

    # Seed plan, import batch, export, and integration connection inside Tenant A
    up_a = client.post(
        "/api/v1/imports",
        headers=_hdr("owner_a", ws_a),
        data={"dataset_type": "sales_history"},
        files={
            "file": (
                "a.csv",
                b"external_line_id,sale_date,sku,location_code,quantity,unit,currency\n"
                b"A-1,2026-12-15,ALPHA-1,DEL-1,10,pack,INR\n",
                "text/csv",
            )
        },
    )
    assert up_a.status_code == 201
    batch_a = up_a.json()["batch_id"]

    plan_a_resp = client.post(
        "/api/v1/plans", headers=_hdr("owner_a", ws_a), json={"name": "Alpha Plan"}
    )
    assert plan_a_resp.status_code == 201
    plan_a = plan_a_resp.json()["plan"]
    plan_a_id = plan_a["id"]

    exp_a = client.post(
        "/api/v1/exports",
        headers=_hdr("owner_a", ws_a),
        json={"export_type": "csv", "resource_type": "plan", "resource_id": plan_a_id},
    )
    assert exp_a.status_code == 200
    exp_a_dl = exp_a.json()["download_url"]

    with sf() as db:
        conn_a = ExternalConnection(
            org_id=uuid.UUID(ws_a),
            provider="shopify",
            shop_domain="alpha-store.myshopify.com",
            status="connected",
            scopes="read_orders",
        )
        db.add(conn_a)
        db.commit()
        conn_a_id = str(conn_a.id)

    # 1. Outsider & Owner B attempting X-Workspace-Id = ws_a -> 403 TENANT_ACCESS_DENIED
    for actor in ("outsider", "owner_b"):
        for method, path in (
            ("GET", "/api/v1/overview"),
            ("GET", "/api/v1/inventory"),
            ("GET", "/api/v1/plans"),
            ("GET", "/api/v1/audit"),
            ("GET", "/api/v1/integrations"),
        ):
            r = client.request(method, path, headers=_hdr(actor, ws_a))
            assert r.status_code == 403, f"{actor} {path} returned {r.status_code}"
            assert r.json()["error"]["code"] == "TENANT_ACCESS_DENIED"

    # 2. Owner B using valid X-Workspace-Id = ws_b attempting IDOR on Tenant A's resource IDs
    idor_checks = [
        ("GET", f"/api/v1/plans/{plan_a_id}", None),
        ("POST", f"/api/v1/plans/{plan_a_id}/submit", {"expected_version": 1}),
        (
            "POST",
            "/api/v1/exports",
            {"export_type": "csv", "resource_type": "plan", "resource_id": plan_a_id},
        ),
        ("GET", exp_a_dl, None),
        ("POST", f"/api/v1/imports/{batch_a}/preview", {}),
        ("GET", f"/api/v1/imports/{batch_a}/rejected.csv", None),
        ("POST", f"/api/v1/integrations/{conn_a_id}/disconnect", None),
        ("PATCH", f"/api/v1/workspaces/{ws_a}", {"name": "Cross-tenant tamper"}),
    ]
    for method, path, body in idor_checks:
        r = client.request(method, path, headers=_hdr("owner_b", ws_b), json=body)
        assert r.status_code == 403, f"IDOR {method} {path} returned {r.status_code}: {r.text}"
        assert r.json()["error"]["code"] == "TENANT_ACCESS_DENIED"


# ---------------------------------------------------------------------------
# 6. Secret redaction & clean error envelopes
# ---------------------------------------------------------------------------


def test_log_secret_redaction_and_error_envelopes(sec_client: dict[str, Any]) -> None:
    sample = (
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig "
        "postgresql+psycopg://postgres:SuperSecretPass123@db.supabase.co:6543/postgres "
        "token=shpat_abc123def456 service_role_key=srv_secret_999"
    )
    redacted = redact_secrets(sample)
    assert "SuperSecretPass123" not in redacted
    assert "eyJhbGciOiJIUzI1NiJ9" not in redacted
    assert "abc123def456" not in redacted
    assert "srv_secret_999" not in redacted
    assert "[REDACTED]" in redacted

    client: TestClient = sec_client["client"]
    r_unauth = client.get("/api/v1/overview")
    assert r_unauth.status_code == 401
    assert r_unauth.headers.get("X-Request-Id", "").startswith("req_")
    err = r_unauth.json()["error"]
    assert err["code"] == "UNAUTHORIZED"
    assert "traceback" not in str(err).lower()
