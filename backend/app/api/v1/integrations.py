"""Shopify Admin GraphQL connector routes (connect, callback, sync, disconnect, webhooks)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import WorkspaceContext, get_workspace_context, require_roles
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import get_db
from app.integrations.shopify import (
    complete_shopify_callback,
    disconnect_integration,
    initiate_shopify_connect,
    list_integrations,
    sync_shopify_connection,
    verify_shopify_webhook_hmac,
)

router = APIRouter(prefix="/integrations", tags=["integrations"])


class ShopifyConnectBody(BaseModel):
    shop_domain: str = Field(min_length=3, max_length=255)


@router.get("")
def get_integrations(
    ctx: WorkspaceContext = Depends(get_workspace_context),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return {"integrations": list_integrations(db, org=ctx.org)}


@router.post("/shopify/connect")
def connect_shopify(
    body: ShopifyConnectBody,
    ctx: WorkspaceContext = Depends(require_roles("owner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return initiate_shopify_connect(
        db, org=ctx.org, actor=ctx.user, shop_domain=body.shop_domain
    )


@router.get("/shopify/callback")
def shopify_oauth_callback(
    request: Request,
    shop: str = Query(...),
    code: str = Query(...),
    state: str = Query(...),
    hmac: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conn = complete_shopify_callback(
        db,
        shop=shop,
        code=code,
        state=state,
        hmac_param=hmac,
        query_params=dict(request.query_params),
    )
    return {
        "connection_id": str(conn.id),
        "shop_domain": conn.shop_domain,
        "status": conn.status,
    }


@router.post("/{connection_id}/sync")
def trigger_shopify_sync(
    connection_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_roles("owner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return sync_shopify_connection(
        db, org=ctx.org, actor=ctx.user, connection_id=connection_id
    )


@router.post("/{connection_id}/disconnect")
def disconnect_shopify(
    connection_id: uuid.UUID,
    ctx: WorkspaceContext = Depends(require_roles("owner")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conn = disconnect_integration(
        db, org=ctx.org, actor=ctx.user, connection_id=connection_id
    )
    return {"connection_id": str(conn.id), "status": conn.status}


@router.post("/shopify/webhooks")
async def receive_shopify_webhook(
    request: Request,
    x_shopify_hmac_sha256: str | None = Header(default=None, alias="X-Shopify-Hmac-Sha256"),
    x_shopify_topic: str | None = Header(default=None, alias="X-Shopify-Topic"),
) -> dict[str, Any]:
    raw_body = await request.body()
    secret = get_settings().SHOPIFY_CLIENT_SECRET or ""
    if not verify_shopify_webhook_hmac(raw_body, x_shopify_hmac_sha256, secret):
        raise AppError(401, "UNAUTHORIZED", "Invalid Shopify webhook HMAC signature.")
    return {"status": "accepted", "topic": x_shopify_topic or "unknown"}
