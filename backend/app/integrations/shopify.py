"""Read-only Shopify Admin GraphQL (2026-07) adapter with SSRF, Fernet, throttle, and 401 safety."""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import random
import re
import secrets
import time
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.service import record_audit_event
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import decrypt_secret, encrypt_secret, hash_token
from app.db.base import utcnow
from app.db.models import (
    Alert,
    ExternalConnection,
    Location,
    Order,
    OrderLine,
    Organisation,
    Product,
    Profile,
    StockSnapshot,
    SyncCursor,
)
from app.db.plan_state import mark_active_plans_stale

SHOPIFY_MIN_SCOPES = (
    "read_products",
    "read_orders",
    "read_inventory",
    "read_locations",
)
_SHOPIFY_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.myshopify\.com$")


def validate_shopify_domain(raw_domain: str) -> str:
    """Strictly validate `<shop>.myshopify.com` preventing SSRF, IPs, localhost, and ports."""
    candidate = (raw_domain or "").strip().lower()
    if not candidate:
        raise AppError(422, "VALIDATION_ERROR", "shop_domain is required.")

    if "://" in candidate:
        if not candidate.startswith("https://"):
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Only HTTPS <shop>.myshopify.com domains are permitted.",
            )
        parsed = urlparse(candidate)
        if parsed.path not in {"", "/"} or parsed.query or parsed.fragment or parsed.params:
            raise AppError(422, "VALIDATION_ERROR", "shop_domain must not contain paths or queries.")
        if parsed.username or parsed.password or parsed.port is not None:
            raise AppError(422, "VALIDATION_ERROR", "shop_domain must not contain credentials or ports.")
        candidate = parsed.hostname or ""

    if any(ch in candidate for ch in ("/", "?", "#", "@", ":", "\\", " ")):
        raise AppError(422, "VALIDATION_ERROR", "Invalid Shopify shop domain format.")

    if candidate in {"localhost", "localhost.localdomain"}:
        raise AppError(422, "VALIDATION_ERROR", "Localhost domains are rejected.")

    try:
        ipaddress.ip_address(candidate.strip("[]"))
        raise AppError(422, "VALIDATION_ERROR", "IP addresses are rejected for Shopify domains.")
    except ValueError:
        pass

    if not _SHOPIFY_HOST_RE.match(candidate):
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "shop_domain must strictly match '<store>.myshopify.com'.",
        )
    return candidate


def build_shopify_graphql_url(shop_domain: str, api_version: str | None = None) -> str:
    """Construct SSRF-validated Shopify Admin GraphQL endpoint URL."""
    host = validate_shopify_domain(shop_domain)
    version = (api_version or get_settings().SHOPIFY_API_VERSION or "2026-07").strip()
    if not re.match(r"^\d{4}-\d{2}$", version):
        raise AppError(422, "VALIDATION_ERROR", "Invalid Shopify API version.")
    url = f"https://{host}/admin/api/{version}/graphql.json"
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != host:
        raise AppError(422, "VALIDATION_ERROR", "Untrusted Shopify endpoint URL.")
    return url


def verify_shopify_webhook_hmac(raw_body: bytes, hmac_header: str | None, secret: str) -> bool:
    """Verify `X-Shopify-Hmac-Sha256` base64 HMAC signature."""
    if not hmac_header or not secret:
        return False
    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).digest()
    expected = base64.b64encode(digest).decode("utf-8")
    return hmac.compare_digest(expected, hmac_header.strip())


def verify_shopify_oauth_hmac(query_params: dict[str, str], secret: str) -> bool:
    """Verify Shopify OAuth callback HMAC query parameter."""
    received = query_params.get("hmac")
    if not received or not secret:
        return False
    pairs = sorted((k, v) for k, v in query_params.items() if k not in {"hmac", "signature"})
    message = "&".join(f"{k}={v}" for k, v in pairs)
    expected = hmac.new(
        secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, received)


def list_integrations(db: Session, *, org: Organisation) -> list[dict[str, Any]]:
    """List workspace store integrations, surfacing `connection_required` when unconfigured."""
    settings = get_settings()
    conns = list(
        db.scalars(
            select(ExternalConnection).where(ExternalConnection.org_id == org.id)
        ).all()
    )
    if not conns:
        return [
            {
                "id": None,
                "provider": "shopify",
                "status": "connection_required",
                "shop_domain": None,
                "last_sync_at": None,
                "last_error_code": None,
                "last_error_message": None,
                "required_scopes": list(SHOPIFY_MIN_SCOPES),
                "credentials_configured": settings.has_shopify_credentials,
            }
        ]
    return [
        {
            "id": str(c.id),
            "provider": c.provider,
            "status": c.status,
            "shop_domain": c.shop_domain,
            "last_sync_at": c.last_sync_at.isoformat() if c.last_sync_at else None,
            "last_error_code": c.last_error_code,
            "last_error_message": c.last_error_message,
            "required_scopes": list(SHOPIFY_MIN_SCOPES),
            "credentials_configured": settings.has_shopify_credentials,
        }
        for c in conns
    ]


def initiate_shopify_connect(
    db: Session,
    *,
    org: Organisation,
    actor: Profile,
    shop_domain: str,
) -> dict[str, Any]:
    """Validate shop domain & credentials and build read-only Shopify OAuth authorize URL."""
    clean_shop = validate_shopify_domain(shop_domain)
    settings = get_settings()
    if not settings.has_shopify_credentials:
        raise AppError(
            422,
            "CONNECTION_REQUIRED_CREDENTIALS",
            "Shopify app credentials (SHOPIFY_CLIENT_ID / SHOPIFY_CLIENT_SECRET) are not configured. "
            "Use CSV/XLSX upload or configure Shopify app credentials in server settings.",
            details={
                "provider": "shopify",
                "status": "connection_required",
                "required_env_vars": ["SHOPIFY_CLIENT_ID", "SHOPIFY_CLIENT_SECRET"],
            },
        )

    raw_state = secrets.token_urlsafe(24)
    conn = db.scalar(
        select(ExternalConnection).where(
            ExternalConnection.org_id == org.id,
            ExternalConnection.provider == "shopify",
            ExternalConnection.shop_domain == clean_shop,
        )
    )
    if conn is None:
        conn = ExternalConnection(
            org_id=org.id,
            provider="shopify",
            shop_domain=clean_shop,
            status="pending_oauth",
            scopes=",".join(SHOPIFY_MIN_SCOPES),
            oauth_state_hash=hash_token(raw_state),
            created_by_user_id=actor.id,
        )
        db.add(conn)
        db.flush()
    else:
        conn.status = "pending_oauth"
        conn.scopes = ",".join(SHOPIFY_MIN_SCOPES)
        conn.oauth_state_hash = hash_token(raw_state)

    redirect_uri = f"{settings.APP_BASE_URL.rstrip('/')}/api/v1/integrations/shopify/callback"
    params = urlencode(
        {
            "client_id": settings.SHOPIFY_CLIENT_ID,
            "scope": ",".join(SHOPIFY_MIN_SCOPES),
            "redirect_uri": redirect_uri,
            "state": raw_state,
        }
    )
    authorize_url = f"https://{clean_shop}/admin/oauth/authorize?{params}"

    record_audit_event(
        db,
        org_id=org.id,
        actor_user_id=actor.id,
        actor_label=actor.email,
        action="shopify_connect_initiated",
        resource_type="external_connection",
        resource_id=str(conn.id),
        details={"shop_domain": clean_shop, "scopes": list(SHOPIFY_MIN_SCOPES)},
    )
    db.commit()
    return {
        "connection_id": str(conn.id),
        "shop_domain": clean_shop,
        "authorize_url": authorize_url,
        "state": raw_state,
    }


def complete_shopify_callback(
    db: Session,
    *,
    shop: str,
    code: str,
    state: str,
    hmac_param: str | None = None,
    query_params: dict[str, str] | None = None,
    http_client: httpx.Client | None = None,
) -> ExternalConnection:
    """Exchange Shopify OAuth code and store Fernet-encrypted read-only access token."""
    clean_shop = validate_shopify_domain(shop)
    settings = get_settings()
    if not settings.has_shopify_credentials:
        raise AppError(
            422,
            "CONNECTION_REQUIRED_CREDENTIALS",
            "Shopify app credentials are not configured.",
        )

    if query_params and hmac_param and not verify_shopify_oauth_hmac(
        query_params, settings.SHOPIFY_CLIENT_SECRET or ""
    ):
        raise AppError(401, "UNAUTHORIZED", "Invalid Shopify OAuth HMAC signature.")

    conn = db.scalar(
        select(ExternalConnection).where(
            ExternalConnection.provider == "shopify",
            ExternalConnection.shop_domain == clean_shop,
            ExternalConnection.oauth_state_hash == hash_token(state),
        )
    )
    if conn is None:
        raise AppError(401, "UNAUTHORIZED", "Invalid or expired Shopify OAuth state.")

    token_url = f"https://{clean_shop}/admin/oauth/access_token"
    client = http_client or httpx.Client(follow_redirects=False, timeout=15.0)
    close_client = http_client is None
    try:
        resp = client.post(
            token_url,
            json={
                "client_id": settings.SHOPIFY_CLIENT_ID,
                "client_secret": settings.SHOPIFY_CLIENT_SECRET,
                "code": code,
            },
        )
        if 300 <= resp.status_code < 400:
            raise AppError(422, "VALIDATION_ERROR", "Unexpected redirect from Shopify OAuth.")
        if resp.status_code != 200:
            raise AppError(401, "UNAUTHORIZED", "Shopify OAuth token exchange failed.")
        payload = resp.json()
        access_token = payload.get("access_token")
        if not access_token:
            raise AppError(401, "UNAUTHORIZED", "Shopify OAuth response missing access token.")
    finally:
        if close_client:
            client.close()

    conn.encrypted_access_token = encrypt_secret(access_token)
    conn.oauth_state_hash = None
    conn.status = "connected"
    conn.last_error_code = None
    conn.last_error_message = None
    db.commit()
    db.refresh(conn)
    return conn


def disconnect_integration(
    db: Session,
    *,
    org: Organisation,
    actor: Profile,
    connection_id: uuid.UUID,
) -> ExternalConnection:
    """Clear encrypted access token and mark connection disconnected."""
    conn = db.get(ExternalConnection, connection_id)
    if conn is None:
        raise AppError(404, "NOT_FOUND", "Integration connection not found.")
    if conn.org_id != org.id:
        raise AppError(403, "TENANT_ACCESS_DENIED", "Integration belongs to another workspace.")

    conn.encrypted_access_token = None
    conn.oauth_state_hash = None
    conn.status = "disconnected"
    record_audit_event(
        db,
        org_id=org.id,
        actor_user_id=actor.id,
        actor_label=actor.email,
        action="shopify_disconnected",
        resource_type="external_connection",
        resource_id=str(conn.id),
        details={"shop_domain": conn.shop_domain},
    )
    db.commit()
    db.refresh(conn)
    return conn


class ShopifyGraphQLClient:
    """Read-only Shopify Admin GraphQL client with cursor pagination, throttle & 429/401 handling."""

    def __init__(
        self,
        *,
        shop_domain: str,
        access_token: str,
        api_version: str = "2026-07",
        http_client: httpx.Client | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        max_retries: int = 3,
    ) -> None:
        self.url = build_shopify_graphql_url(shop_domain, api_version)
        self.access_token = access_token
        self._external_client = http_client
        self._sleep = sleep_fn
        self._max_retries = max_retries

    def execute(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        """Execute a GraphQL query handling leaky-bucket pacing, 429 retries, and 401 expiry."""
        client = self._external_client or httpx.Client(follow_redirects=False, timeout=20.0)
        close_client = self._external_client is None
        headers = {
            "X-Shopify-Access-Token": self.access_token,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        try:
            attempt = 0
            while True:
                resp = client.post(
                    self.url,
                    json={"query": query, "variables": variables or {}},
                    headers=headers,
                )
                if 300 <= resp.status_code < 400:
                    raise AppError(
                        422,
                        "VALIDATION_ERROR",
                        "Shopify endpoint returned disallowed redirect.",
                    )
                if resp.status_code == 401:
                    raise AppError(
                        401,
                        "TOKEN_EXPIRED",
                        "Shopify access token expired or was revoked.",
                    )
                if resp.status_code == 429:
                    if attempt >= self._max_retries:
                        raise AppError(
                            429,
                            "RATE_LIMITED",
                            "Shopify API rate limit persisted after retries.",
                            headers={"Retry-After": resp.headers.get("Retry-After", "2")},
                        )
                    retry_after_raw = resp.headers.get("Retry-After", "1")
                    try:
                        base_wait = max(0.05, float(retry_after_raw))
                    except ValueError:
                        base_wait = 1.0
                    jitter = random.uniform(0.02, 0.15)
                    self._sleep(min(base_wait + jitter, 5.0))
                    attempt += 1
                    continue

                if resp.status_code >= 400:
                    raise AppError(
                        502,
                        "SHOPIFY_API_ERROR",
                        f"Shopify GraphQL returned HTTP {resp.status_code}.",
                    )

                body = resp.json()
                throttle = (
                    body.get("extensions", {}).get("cost", {}).get("throttleStatus", {})
                )
                available = throttle.get("currentlyAvailable")
                restore_rate = throttle.get("restoreRate", 100)
                if (
                    isinstance(available, (int, float))
                    and isinstance(restore_rate, (int, float))
                    and restore_rate > 0
                    and available < 200
                ):
                    wait_sec = min((200.0 - float(available)) / float(restore_rate), 2.0)
                    if wait_sec > 0:
                        self._sleep(wait_sec)

                if body.get("errors"):
                    err_msgs = " ".join(
                        str(e.get("message", "")) for e in body["errors"] if isinstance(e, dict)
                    )
                    if "unauthorized" in err_msgs.lower() or "invalid api key" in err_msgs.lower():
                        raise AppError(
                            401,
                            "TOKEN_EXPIRED",
                            "Shopify access token expired or unauthorized.",
                        )
                    raise AppError(502, "SHOPIFY_GRAPHQL_ERROR", err_msgs or "GraphQL error.")
                return body
        finally:
            if close_client:
                client.close()


_ORDERS_QUERY = """
query SyncOrders($first: Int!, $after: String, $query: String) {
  orders(first: $first, after: $after, query: $query, sortKey: UPDATED_AT) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id
      name
      createdAt
      cancelledAt
      updatedAt
      currencyCode
      lineItems(first: 50) {
        nodes {
          id
          sku
          quantity
          originalUnitPriceSet { shopMoney { amount currencyCode } }
        }
      }
      fulfillments(first: 10) {
        location { legacyResourceId name }
      }
    }
  }
}
"""

_INVENTORY_QUERY = """
query SyncInventory($first: Int!, $after: String) {
  inventoryItems(first: $first, after: $after) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id
      sku
      variant {
        displayName
        product { title productType status }
      }
      inventoryLevels(first: 20) {
        nodes {
          updatedAt
          location { legacyResourceId name }
          quantities(names: ["on_hand", "committed", "unavailable", "available"]) {
            name
            quantity
          }
        }
      }
    }
  }
}
"""


def sync_shopify_connection(
    db: Session,
    *,
    org: Organisation,
    actor: Profile,
    connection_id: uuid.UUID,
    http_client: httpx.Client | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Run incremental Shopify GraphQL sync preserving cursor & snapshots on 401 expiry."""
    conn = db.get(ExternalConnection, connection_id)
    if conn is None:
        raise AppError(404, "NOT_FOUND", "Integration connection not found.")
    if conn.org_id != org.id:
        raise AppError(403, "TENANT_ACCESS_DENIED", "Integration belongs to another workspace.")
    if not conn.shop_domain or not conn.encrypted_access_token:
        raise AppError(
            422,
            "CONNECTION_REQUIRED_CREDENTIALS",
            "Shopify connection has no active encrypted access token.",
        )

    token = decrypt_secret(conn.encrypted_access_token)
    client = ShopifyGraphQLClient(
        shop_domain=conn.shop_domain,
        access_token=token,
        api_version=get_settings().SHOPIFY_API_VERSION,
        http_client=http_client,
        sleep_fn=sleep_fn,
    )

    orders_cursor = db.scalar(
        select(SyncCursor).where(
            SyncCursor.org_id == org.id,
            SyncCursor.connection_id == conn.id,
            SyncCursor.resource_name == "orders",
        )
    )
    if orders_cursor is None:
        orders_cursor = SyncCursor(
            org_id=org.id,
            connection_id=conn.id,
            resource_name="orders",
            overlap_seconds=300,
        )
        db.add(orders_cursor)
        db.flush()

    inv_cursor = db.scalar(
        select(SyncCursor).where(
            SyncCursor.org_id == org.id,
            SyncCursor.connection_id == conn.id,
            SyncCursor.resource_name == "inventory_levels",
        )
    )
    if inv_cursor is None:
        inv_cursor = SyncCursor(
            org_id=org.id,
            connection_id=conn.id,
            resource_name="inventory_levels",
            overlap_seconds=300,
        )
        db.add(inv_cursor)
        db.flush()

    orders_synced = 0
    snapshots_synced = 0
    try:
        # 1. Paginate orders using overlap window & cursor
        query_filter = None
        if orders_cursor.last_synced_updated_at is not None:
            since = orders_cursor.last_synced_updated_at - timedelta(
                seconds=orders_cursor.overlap_seconds
            )
            query_filter = f"updated_at:>={since.isoformat()}"

        after_cursor = orders_cursor.cursor_value
        while True:
            res = client.execute(
                _ORDERS_QUERY,
                {"first": 50, "after": after_cursor, "query": query_filter},
            )
            orders_block = res.get("data", {}).get("orders", {})
            nodes = orders_block.get("nodes", [])
            for node in nodes:
                orders_synced += _upsert_shopify_order(db, org, node)
            page_info = orders_block.get("pageInfo", {})
            if page_info.get("endCursor"):
                orders_cursor.cursor_value = page_info["endCursor"]
            orders_cursor.items_synced += len(nodes)
            orders_cursor.last_synced_updated_at = utcnow()
            db.flush()
            if not page_info.get("hasNextPage"):
                break
            after_cursor = page_info.get("endCursor")

        # 2. Paginate inventory levels
        inv_after = inv_cursor.cursor_value
        while True:
            res = client.execute(_INVENTORY_QUERY, {"first": 50, "after": inv_after})
            inv_block = res.get("data", {}).get("inventoryItems", {})
            nodes = inv_block.get("nodes", [])
            for node in nodes:
                snapshots_synced += _upsert_shopify_inventory(db, org, node)
            page_info = inv_block.get("pageInfo", {})
            if page_info.get("endCursor"):
                inv_cursor.cursor_value = page_info["endCursor"]
            inv_cursor.items_synced += len(nodes)
            inv_cursor.last_synced_updated_at = utcnow()
            db.flush()
            if not page_info.get("hasNextPage"):
                break
            inv_after = page_info.get("endCursor")

    except AppError as exc:
        if exc.code == "TOKEN_EXPIRED":
            # Roll back partial uncommitted mutations while preserving prior committed cursors/snapshots
            db.rollback()
            fresh_conn = db.get(ExternalConnection, connection_id)
            if fresh_conn is not None:
                fresh_conn.status = "token_expired"
                fresh_conn.last_error_code = "TOKEN_EXPIRED"
                fresh_conn.last_error_message = exc.message
                db.add(
                    Alert(
                        org_id=org.id,
                        alert_type="token_expired",
                        severity="critical",
                        reference_type="external_connection",
                        reference_id=str(fresh_conn.id),
                        title="Shopify token expired",
                        message=f"Reconnect {fresh_conn.shop_domain}; last cursor and snapshots preserved.",
                    )
                )
                db.commit()
            raise AppError(
                401,
                "TOKEN_EXPIRED",
                "Shopify access token expired; reconnect required. Last cursor and snapshots preserved.",
                details={"connection_status": "token_expired", "cursor_preserved": True},
            ) from exc
        raise

    conn.status = "connected"
    conn.last_sync_at = utcnow()
    conn.last_error_code = None
    conn.last_error_message = None

    if snapshots_synced > 0:
        mark_active_plans_stale(
            db,
            org_id=org.id,
            actor_user_id=actor.id,
            actor_label=actor.email,
            reason=f"Shopify sync ({conn.shop_domain}) updated inventory snapshots.",
        )

    record_audit_event(
        db,
        org_id=org.id,
        actor_user_id=actor.id,
        actor_label=actor.email,
        action="shopify_sync_completed",
        resource_type="external_connection",
        resource_id=str(conn.id),
        details={"orders_synced": orders_synced, "snapshots_synced": snapshots_synced},
    )
    db.commit()
    return {
        "connection_id": str(conn.id),
        "status": conn.status,
        "orders_synced": orders_synced,
        "snapshots_synced": snapshots_synced,
        "last_sync_at": conn.last_sync_at.isoformat(),
    }


def _upsert_shopify_order(db: Session, org: Organisation, node: dict[str, Any]) -> int:
    ext_order_id = str(node.get("id", ""))
    if not ext_order_id:
        return 0
    currency = str(node.get("currencyCode") or org.currency).upper()
    if currency != org.currency:
        raise AppError(
            422,
            "CURRENCY_MISMATCH",
            f"Shopify order currency '{currency}' mismatches workspace '{org.currency}'.",
        )
    created_raw = str(node.get("createdAt") or utcnow().isoformat())
    ordered_at = datetime.fromisoformat(created_raw.replace("Z", "+00:00")).astimezone(UTC)
    sale_d: date = ordered_at.date()
    cancelled = node.get("cancelledAt") is not None

    order = db.scalar(
        select(Order).where(Order.org_id == org.id, Order.external_order_id == ext_order_id)
    )
    if order is None:
        order = Order(
            org_id=org.id,
            external_order_id=ext_order_id,
            order_number=str(node.get("name") or ext_order_id),
            source="shopify",
            sale_date=sale_d,
            ordered_at=ordered_at,
            status="cancelled" if cancelled else "completed",
            currency=currency,
        )
        db.add(order)
        db.flush()

    loc_code = "SHOPIFY-DEFAULT"
    fulfillments = node.get("fulfillments") or []
    if fulfillments and isinstance(fulfillments[0], dict):
        loc_info = fulfillments[0].get("location") or {}
        if loc_info.get("legacyResourceId"):
            loc_code = f"SHP-{loc_info['legacyResourceId']}"

    loc = db.scalar(select(Location).where(Location.org_id == org.id, Location.code == loc_code))
    if loc is None:
        loc = Location(org_id=org.id, code=loc_code, name=loc_code, timezone=org.timezone)
        db.add(loc)
        db.flush()

    count = 0
    for li in (node.get("lineItems") or {}).get("nodes", []):
        sku = str(li.get("sku") or "").strip()
        ext_line_id = str(li.get("id") or "")
        if not sku or not ext_line_id:
            continue
        prod = db.scalar(select(Product).where(Product.org_id == org.id, Product.sku == sku))
        if prod is None:
            prod = Product(
                org_id=org.id,
                sku=sku,
                name=sku,
                base_unit=org.default_unit,
                currency=org.currency,
            )
            db.add(prod)
            db.flush()

        existing_line = db.scalar(
            select(OrderLine).where(
                OrderLine.org_id == org.id, OrderLine.external_line_id == ext_line_id
            )
        )
        if existing_line is not None:
            continue

        price_minor = None
        price_str = (
            (li.get("originalUnitPriceSet") or {}).get("shopMoney", {}).get("amount")
        )
        if price_str is not None:
            price_minor = int((Decimal(str(price_str)) * Decimal("100")).quantize(Decimal("1")))

        db.add(
            OrderLine(
                org_id=org.id,
                order_id=order.id,
                product_id=prod.id,
                location_id=loc.id,
                external_line_id=ext_line_id,
                sale_date=sale_d,
                quantity=Decimal(str(li.get("quantity", 0))),
                unit=prod.base_unit,
                unit_price_minor=price_minor,
                currency=currency,
                status="cancelled" if cancelled else "sold",
            )
        )
        count += 1
    return count


def _upsert_shopify_inventory(db: Session, org: Organisation, node: dict[str, Any]) -> int:
    sku = str(node.get("sku") or "").strip()
    if not sku:
        return 0
    variant = node.get("variant") or {}
    product_info = variant.get("product") or {}
    title = str(product_info.get("title") or sku)
    category = str(product_info.get("productType") or "General")

    prod = db.scalar(select(Product).where(Product.org_id == org.id, Product.sku == sku))
    if prod is None:
        prod = Product(
            org_id=org.id,
            sku=sku,
            name=title,
            category=category,
            base_unit=org.default_unit,
            currency=org.currency,
        )
        db.add(prod)
        db.flush()

    synced = 0
    for lvl in (node.get("inventoryLevels") or {}).get("nodes", []):
        loc_info = lvl.get("location") or {}
        loc_code = (
            f"SHP-{loc_info['legacyResourceId']}"
            if loc_info.get("legacyResourceId")
            else "SHOPIFY-DEFAULT"
        )
        loc_name = str(loc_info.get("name") or loc_code)
        loc = db.scalar(select(Location).where(Location.org_id == org.id, Location.code == loc_code))
        if loc is None:
            loc = Location(org_id=org.id, code=loc_code, name=loc_name, timezone=org.timezone)
            db.add(loc)
            db.flush()

        qtys = {
            q["name"]: Decimal(str(q["quantity"]))
            for q in (lvl.get("quantities") or [])
            if isinstance(q, dict) and "name" in q
        }
        on_hand = max(Decimal("0"), qtys.get("on_hand", qtys.get("available", Decimal("0"))))
        reserved = max(Decimal("0"), qtys.get("committed", Decimal("0")))
        unavailable = max(Decimal("0"), qtys.get("unavailable", Decimal("0")))
        ts_raw = str(lvl.get("updatedAt") or utcnow().isoformat())
        as_of_at = datetime.fromisoformat(ts_raw.replace("Z", "+00:00")).astimezone(UTC)

        exists_snap = db.scalar(
            select(StockSnapshot.id).where(
                StockSnapshot.org_id == org.id,
                StockSnapshot.product_id == prod.id,
                StockSnapshot.location_id == loc.id,
                StockSnapshot.as_of_at == as_of_at,
            )
        )
        if exists_snap is None:
            db.add(
                StockSnapshot(
                    org_id=org.id,
                    product_id=prod.id,
                    location_id=loc.id,
                    source_ref=f"shopify:{node.get('id')}",
                    as_of_at=as_of_at,
                    as_of_date=as_of_at.date(),
                    physical_on_hand=on_hand,
                    reserved_units=reserved,
                    unavailable_units=unavailable,
                    unit=prod.base_unit,
                )
            )
            synced += 1
    return synced
