"""SQLAlchemy 2.0 ORM models for all 36 StockMind entities."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import JSON_TYPE, UUID_TYPE, Base, new_uuid, utcnow


class Organisation(Base):
    __tablename__ = "organisations"
    __table_args__ = (
        CheckConstraint("review_interval_days >= 1", name="ck_org_review_interval"),
        CheckConstraint(
            "service_level_target > 0 AND service_level_target < 1",
            name="ck_org_service_level",
        ),
        CheckConstraint("retention_days >= 1", name="ck_org_retention_days"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    review_interval_days: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    default_unit: Mapped[str] = mapped_column(String(32), default="unit", nullable=False)
    service_level_target: Mapped[Decimal] = mapped_column(
        Numeric(5, 4), default=Decimal("0.9500"), nullable=False
    )
    two_person_review: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    allow_solo_owner_approval: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    retention_days: Mapped[int] = mapped_column(Integer, default=365, nullable=False)
    use_india_holidays: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    planner_can_export: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class Profile(Base):
    __tablename__ = "profiles"

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    auth_revoked_after: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    primary_org_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("org_id", "user_id", name="uq_membership_org_user"),
        CheckConstraint(
            "role IN ('owner','planner','approver','viewer')", name="ck_membership_role"
        ),
        CheckConstraint(
            "status IN ('active','suspended','removed')", name="ck_membership_status"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("profiles.id", ondelete="CASCADE"), index=True, nullable=False
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    can_export: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class Invitation(Base):
    __tablename__ = "invitations"
    __table_args__ = (
        CheckConstraint(
            "role IN ('owner','planner','approver','viewer')", name="ck_invitation_role"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    can_export: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    invited_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    accepted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Location(Base):
    __tablename__ = "locations"
    __table_args__ = (UniqueConstraint("org_id", "code", name="uq_location_org_code"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    location_type: Mapped[str] = mapped_column(String(32), default="warehouse", nullable=False)
    timezone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_closed_days_json: Mapped[dict[str, Any] | list[Any] | None] = mapped_column(
        JSON_TYPE, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class Supplier(Base):
    __tablename__ = "suppliers"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_supplier_org_code"),
        CheckConstraint("lead_time_days >= 0", name="ck_supplier_lead_time"),
        CheckConstraint(
            "calendar_type IN ('calendar_days','working_days')",
            name="ck_supplier_calendar_type",
        ),
        CheckConstraint("min_order_value_minor >= 0", name="ck_supplier_mov"),
        CheckConstraint("landed_charge_minor >= 0", name="ck_supplier_landed"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    lead_time_days: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    calendar_type: Mapped[str] = mapped_column(
        String(32), default="calendar_days", nullable=False
    )
    min_order_value_minor: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    landed_charge_minor: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    observed_avg_delay_days: Mapped[Decimal] = mapped_column(
        Numeric(8, 2), default=Decimal("0"), nullable=False
    )
    contact_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("org_id", "sku", name="uq_product_org_sku"),
        CheckConstraint("status IN ('active','discontinued')", name="ck_product_status"),
        CheckConstraint(
            "selling_price_minor IS NULL OR selling_price_minor >= 0",
            name="ck_product_selling_price",
        ),
        CheckConstraint(
            "shelf_life_days IS NULL OR shelf_life_days > 0",
            name="ck_product_shelf_life",
        ),
        CheckConstraint("priority_weight > 0", name="ck_product_priority"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    sku: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(120), default="General", nullable=False)
    base_unit: Mapped[str] = mapped_column(String(32), default="unit", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    selling_price_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    shelf_life_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    priority_weight: Mapped[Decimal] = mapped_column(
        Numeric(8, 4), default=Decimal("1.0"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class SkuUnitMapping(Base):
    __tablename__ = "sku_unit_mappings"
    __table_args__ = (
        UniqueConstraint("org_id", "product_id", "from_unit", name="uq_sku_unit_org_prod_from"),
        CheckConstraint("conversion_factor > 0", name="ck_sku_unit_factor"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("products.id", ondelete="CASCADE"), index=True, nullable=False
    )
    from_unit: Mapped[str] = mapped_column(String(32), nullable=False)
    to_base_unit: Mapped[str] = mapped_column(String(32), nullable=False)
    conversion_factor: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SupplierProduct(Base):
    __tablename__ = "supplier_products"
    __table_args__ = (
        UniqueConstraint("org_id", "supplier_id", "product_id", name="uq_sp_org_sup_prod"),
        CheckConstraint("unit_conversion_factor > 0", name="ck_sp_conv_factor"),
        CheckConstraint("moq_units >= 0", name="ck_sp_moq"),
        CheckConstraint("pack_size_units > 0", name="ck_sp_pack_size"),
        CheckConstraint(
            "unit_cost_minor IS NULL OR unit_cost_minor >= 0", name="ck_sp_unit_cost"
        ),
        CheckConstraint(
            "landed_charge_per_unit_minor >= 0", name="ck_sp_landed_per_unit"
        ),
        CheckConstraint(
            "lead_time_days_override IS NULL OR lead_time_days_override >= 0",
            name="ck_sp_lead_time_override",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("suppliers.id", ondelete="CASCADE"), index=True, nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("products.id", ondelete="CASCADE"), index=True, nullable=False
    )
    supplier_sku: Mapped[str | None] = mapped_column(String(128), nullable=True)
    purchase_unit: Mapped[str] = mapped_column(String(32), default="unit", nullable=False)
    unit_conversion_factor: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), default=Decimal("1"), nullable=False
    )
    moq_units: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("1"), nullable=False
    )
    pack_size_units: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("1"), nullable=False
    )
    unit_cost_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    landed_charge_per_unit_minor: Mapped[int] = mapped_column(
        BigInteger, default=0, nullable=False
    )
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    lead_time_days_override: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    cost_history_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON_TYPE, default=list, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ImportBatch(Base):
    __tablename__ = "import_batches"
    __table_args__ = (
        UniqueConstraint("org_id", "commit_idempotency_key", name="uq_import_org_idem"),
        CheckConstraint(
            "dataset_type IN ('sales_history','stock_snapshot','products_suppliers','open_pos','promotions')",
            name="ck_import_dataset_type",
        ),
        CheckConstraint("file_format IN ('csv','xlsx')", name="ck_import_file_format"),
        CheckConstraint(
            "status IN ('uploaded','previewed','committed','reversed','failed')",
            name="ck_import_status",
        ),
        CheckConstraint("total_rows >= 0", name="ck_import_total_rows"),
        CheckConstraint("accepted_rows >= 0", name="ck_import_accepted_rows"),
        CheckConstraint("rejected_rows >= 0", name="ck_import_rejected_rows"),
        CheckConstraint("duplicate_rows >= 0", name="ck_import_duplicate_rows"),
        CheckConstraint("committed_rows >= 0", name="ck_import_committed_rows"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    dataset_type: Mapped[str] = mapped_column(String(40), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_format: Mapped[str] = mapped_column(String(16), nullable=False)
    file_hash_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    file_bytes: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    sheets_json: Mapped[list[str]] = mapped_column(JSON_TYPE, default=list, nullable=False)
    selected_sheet: Mapped[str | None] = mapped_column(String(128), nullable=True)
    detected_columns_json: Mapped[list[str]] = mapped_column(
        JSON_TYPE, default=list, nullable=False
    )
    column_mapping_json: Mapped[dict[str, str]] = mapped_column(
        JSON_TYPE, default=dict, nullable=False
    )
    date_format_preference: Mapped[str | None] = mapped_column(String(8), nullable=True)
    ambiguous_dates_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON_TYPE, default=list, nullable=False
    )
    status: Mapped[str] = mapped_column(String(32), default="uploaded", nullable=False)
    total_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    accepted_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rejected_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duplicate_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    committed_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    proposed_changes_json: Mapped[dict[str, Any]] = mapped_column(
        JSON_TYPE, default=dict, nullable=False
    )
    commit_idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ImportRowIssue(Base):
    __tablename__ = "import_row_issues"
    __table_args__ = (
        CheckConstraint("row_number >= 1", name="ck_issue_row_number"),
        CheckConstraint("severity IN ('error','warning')", name="ck_issue_severity"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    batch_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("import_batches.id", ondelete="CASCADE"), index=True, nullable=False
    )
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), default="error", nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    field_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    raw_row_json: Mapped[dict[str, Any]] = mapped_column(
        JSON_TYPE, default=dict, nullable=False
    )
    is_resolved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ExternalConnection(Base):
    __tablename__ = "external_connections"
    __table_args__ = (
        UniqueConstraint("org_id", "provider", "shop_domain", name="uq_ext_conn_org_prov_shop"),
        CheckConstraint("provider IN ('shopify')", name="ck_ext_conn_provider"),
        CheckConstraint(
            "status IN ('connection_required','pending_oauth','connected','token_expired','disconnected','error')",
            name="ck_ext_conn_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), default="shopify", nullable=False)
    shop_domain: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), default="connection_required", nullable=False
    )
    encrypted_access_token: Mapped[str | None] = mapped_column(Text, nullable=True)
    scopes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    oauth_state_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ExternalMapping(Base):
    __tablename__ = "external_mappings"
    __table_args__ = (
        UniqueConstraint(
            "org_id",
            "connection_id",
            "entity_type",
            "external_id",
            name="uq_ext_map_org_conn_type_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    connection_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE,
        ForeignKey("external_connections.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str] = mapped_column(String(128), nullable=False)
    internal_id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSON_TYPE, default=dict, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class SyncCursor(Base):
    __tablename__ = "sync_cursors"
    __table_args__ = (
        UniqueConstraint(
            "org_id", "connection_id", "resource_name", name="uq_cursor_org_conn_res"
        ),
        CheckConstraint("overlap_seconds >= 0", name="ck_cursor_overlap"),
        CheckConstraint("items_synced >= 0", name="ck_cursor_items"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    connection_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE,
        ForeignKey("external_connections.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    resource_name: Mapped[str] = mapped_column(String(64), nullable=False)
    cursor_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_synced_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    overlap_seconds: Mapped[int] = mapped_column(Integer, default=300, nullable=False)
    items_synced: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="idle", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("org_id", "external_order_id", name="uq_order_org_ext_id"),
        CheckConstraint(
            "status IN ('completed','cancelled','pending','refunded')", name="ck_order_status"
        ),
        CheckConstraint("total_minor >= 0", name="ck_order_total_minor"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    external_order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    order_number: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source: Mapped[str] = mapped_column(String(32), default="csv", nullable=False)
    import_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("import_batches.id", ondelete="SET NULL"), index=True, nullable=True
    )
    sale_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    ordered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fulfilled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="completed", nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    total_minor: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    is_reversed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class OrderLine(Base):
    __tablename__ = "order_lines"
    __table_args__ = (
        UniqueConstraint("org_id", "external_line_id", name="uq_order_line_org_ext_id"),
        CheckConstraint("quantity >= 0", name="ck_order_line_qty"),
        CheckConstraint(
            "unit_price_minor IS NULL OR unit_price_minor >= 0", name="ck_order_line_price"
        ),
        CheckConstraint("status IN ('sold','cancelled','returned')", name="ck_order_line_status"),
        Index("ix_order_lines_org_prod_loc_date", "org_id", "product_id", "location_id", "sale_date"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("orders.id", ondelete="CASCADE"), index=True, nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("products.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    location_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("locations.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    import_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("import_batches.id", ondelete="SET NULL"), index=True, nullable=True
    )
    external_line_id: Mapped[str] = mapped_column(String(160), nullable=False)
    sale_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), default="unit", nullable=False)
    unit_price_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="sold", nullable=False)
    is_promo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    stockout_censored: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_reversed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Return(Base):
    __tablename__ = "returns"
    __table_args__ = (
        UniqueConstraint("org_id", "external_return_id", name="uq_return_org_ext_id"),
        CheckConstraint("quantity >= 0", name="ck_return_qty"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    order_line_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("order_lines.id", ondelete="SET NULL"), nullable=True
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("products.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    location_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("locations.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    import_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("import_batches.id", ondelete="SET NULL"), index=True, nullable=True
    )
    external_return_id: Mapped[str] = mapped_column(String(160), nullable=False)
    return_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), default="unit", nullable=False)
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_reversed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class StockSnapshot(Base):
    __tablename__ = "stock_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "org_id", "product_id", "location_id", "as_of_at", name="uq_snapshot_org_prod_loc_ts"
        ),
        CheckConstraint("physical_on_hand >= 0", name="ck_snapshot_on_hand"),
        CheckConstraint("reserved_units >= 0", name="ck_snapshot_reserved"),
        CheckConstraint("unavailable_units >= 0", name="ck_snapshot_unavailable"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("products.id", ondelete="CASCADE"), index=True, nullable=False
    )
    location_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("locations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    import_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("import_batches.id", ondelete="SET NULL"), index=True, nullable=True
    )
    source_ref: Mapped[str | None] = mapped_column(String(160), nullable=True)
    as_of_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    as_of_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    physical_on_hand: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    reserved_units: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), nullable=False
    )
    unavailable_units: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), nullable=False
    )
    unit: Mapped[str] = mapped_column(String(32), default="unit", nullable=False)
    is_reversed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class InventoryMovement(Base):
    __tablename__ = "inventory_movements"
    __table_args__ = (
        CheckConstraint(
            "movement_type IN ('receipt','sale','return','adjustment','transfer_in','transfer_out','reversal')",
            name="ck_movement_type",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("products.id", ondelete="CASCADE"), index=True, nullable=False
    )
    location_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("locations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    movement_type: Mapped[str] = mapped_column(String(32), nullable=False)
    quantity_delta: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    reference_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reference_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Reservation(Base):
    __tablename__ = "reservations"
    __table_args__ = (
        UniqueConstraint(
            "org_id", "reference_code", "product_id", "location_id", name="uq_res_org_ref_prod_loc"
        ),
        CheckConstraint("quantity >= 0", name="ck_reservation_qty"),
        CheckConstraint(
            "status IN ('active','fulfilled','released')", name="ck_reservation_status"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("products.id", ondelete="CASCADE"), index=True, nullable=False
    )
    location_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("locations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    reference_code: Mapped[str] = mapped_column(String(128), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class Backorder(Base):
    __tablename__ = "backorders"
    __table_args__ = (
        UniqueConstraint(
            "org_id", "reference_code", "product_id", "location_id", name="uq_bo_org_ref_prod_loc"
        ),
        CheckConstraint("quantity >= 0", name="ck_backorder_qty"),
        CheckConstraint("status IN ('open','fulfilled','cancelled')", name="ck_backorder_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("products.id", ondelete="CASCADE"), index=True, nullable=False
    )
    location_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("locations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    reference_code: Mapped[str] = mapped_column(String(128), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    is_reserved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    net_already_subtracted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="open", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (
        UniqueConstraint("org_id", "po_number", name="uq_po_org_number"),
        CheckConstraint(
            "status IN ('draft','confirmed','partially_received','received','cancelled')",
            name="ck_po_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("suppliers.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    location_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("locations.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    import_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("import_batches.id", ondelete="SET NULL"), index=True, nullable=True
    )
    po_number: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="confirmed", nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    order_date: Mapped[date] = mapped_column(Date, nullable=False)
    expected_arrival_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_reversed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class POLine(Base):
    __tablename__ = "po_lines"
    __table_args__ = (
        UniqueConstraint("org_id", "purchase_order_id", "po_line_ref", name="uq_po_line_org_po_ref"),
        CheckConstraint("ordered_qty >= 0", name="ck_po_line_ordered"),
        CheckConstraint("received_qty >= 0", name="ck_po_line_received"),
        CheckConstraint("cancelled_qty >= 0", name="ck_po_line_cancelled"),
        CheckConstraint("already_in_stock_qty >= 0", name="ck_po_line_in_stock"),
        CheckConstraint("unit_conversion_factor > 0", name="ck_po_line_conv"),
        CheckConstraint(
            "unit_cost_minor IS NULL OR unit_cost_minor >= 0", name="ck_po_line_cost"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("purchase_orders.id", ondelete="CASCADE"), index=True, nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("products.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    import_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("import_batches.id", ondelete="SET NULL"), index=True, nullable=True
    )
    po_line_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    ordered_qty: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    received_qty: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), nullable=False
    )
    cancelled_qty: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), nullable=False
    )
    already_in_stock_qty: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), nullable=False
    )
    unit: Mapped[str] = mapped_column(String(32), default="unit", nullable=False)
    unit_conversion_factor: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), default=Decimal("1"), nullable=False
    )
    unit_cost_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    expected_arrival_date: Mapped[date] = mapped_column(Date, nullable=False)
    is_confirmed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_reversed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class POReceipt(Base):
    __tablename__ = "po_receipts"
    __table_args__ = (
        UniqueConstraint("org_id", "receipt_ref", "po_line_id", name="uq_receipt_org_ref_line"),
        CheckConstraint("received_qty >= 0", name="ck_receipt_qty"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    purchase_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("purchase_orders.id", ondelete="CASCADE"), index=True, nullable=False
    )
    po_line_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("po_lines.id", ondelete="CASCADE"), index=True, nullable=False
    )
    receipt_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    received_qty: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class StockPolicy(Base):
    __tablename__ = "stock_policies"
    __table_args__ = (
        UniqueConstraint("org_id", "product_id", "location_id", name="uq_policy_org_prod_loc"),
        CheckConstraint(
            "explicit_safety_stock IS NULL OR explicit_safety_stock >= 0",
            name="ck_policy_safety",
        ),
        CheckConstraint(
            "service_level_target IS NULL OR (service_level_target > 0 AND service_level_target < 1)",
            name="ck_policy_service",
        ),
        CheckConstraint(
            "review_interval_days IS NULL OR review_interval_days >= 1",
            name="ck_policy_review",
        ),
        CheckConstraint(
            "manual_daily_forecast IS NULL OR manual_daily_forecast >= 0",
            name="ck_policy_manual_fc",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("products.id", ondelete="CASCADE"), index=True, nullable=False
    )
    location_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("locations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    explicit_safety_stock: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    service_level_target: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    review_interval_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    manual_daily_forecast: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    promo_dates_json: Mapped[list[str]] = mapped_column(JSON_TYPE, default=list, nullable=False)
    promo_uplift_pct: Mapped[Decimal] = mapped_column(
        Numeric(6, 2), default=Decimal("0"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class AsyncJob(Base):
    __tablename__ = "async_jobs"
    __table_args__ = (
        UniqueConstraint("org_id", "job_type", "idempotency_key", name="uq_job_org_type_idem"),
        CheckConstraint(
            "status IN ('queued','running','completed','failed','cancelled')",
            name="ck_job_status",
        ),
        CheckConstraint("cursor_offset >= 0", name="ck_job_cursor"),
        CheckConstraint("total_items >= 0", name="ck_job_total"),
        CheckConstraint("progress_pct >= 0 AND progress_pct <= 100", name="ck_job_progress"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    job_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cursor_offset: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_items: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    progress_pct: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSON_TYPE, default=dict, nullable=False
    )
    result_json: Mapped[dict[str, Any]] = mapped_column(
        JSON_TYPE, default=dict, nullable=False
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ForecastRun(Base):
    __tablename__ = "forecast_runs"
    __table_args__ = (
        CheckConstraint("horizon_days >= 1", name="ck_fc_run_horizon"),
        CheckConstraint("granularity IN ('daily','weekly')", name="ck_fc_run_granularity"),
        CheckConstraint(
            "status IN ('queued','running','completed','failed','cancelled')",
            name="ck_fc_run_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("async_jobs.id", ondelete="SET NULL"), nullable=True
    )
    cutoff_date: Mapped[date] = mapped_column(Date, nullable=False)
    horizon_days: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    granularity: Mapped[str] = mapped_column(String(16), default="daily", nullable=False)
    data_version: Mapped[str] = mapped_column(String(128), nullable=False)
    random_seed: Mapped[int] = mapped_column(Integer, default=42, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ForecastPrediction(Base):
    __tablename__ = "forecast_predictions"
    __table_args__ = (
        UniqueConstraint(
            "org_id",
            "run_id",
            "product_id",
            "location_id",
            "target_date",
            name="uq_fc_pred_org_run_prod_loc_date",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("forecast_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("products.id", ondelete="CASCADE"), index=True, nullable=False
    )
    location_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("locations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    target_date: Mapped[date] = mapped_column(Date, nullable=False)
    selected_model: Mapped[str] = mapped_column(String(64), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), default="1.0.0", nullable=False)
    demand_segment: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence_level: Mapped[str] = mapped_column(String(32), nullable=False)
    p10: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    p50: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    p90: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    protection_period_quantile: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 4), nullable=True
    )
    explanation_json: Mapped[dict[str, Any]] = mapped_column(
        JSON_TYPE, default=dict, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BacktestMetric(Base):
    __tablename__ = "backtest_metrics"
    __table_args__ = (
        CheckConstraint("horizon_days >= 1", name="ck_bt_horizon"),
        CheckConstraint("sample_size >= 0", name="ck_bt_sample_size"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("forecast_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    baseline_name: Mapped[str] = mapped_column(String(64), nullable=False)
    demand_segment: Mapped[str] = mapped_column(String(32), nullable=False)
    horizon_days: Mapped[int] = mapped_column(Integer, nullable=False)
    mae: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    wape: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    signed_bias: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    interval_coverage: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False)
    is_winner: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sim_fill_rate: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    sim_stockout_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sim_avg_inventory_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    sim_cash_required_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PlanningRun(Base):
    __tablename__ = "planning_runs"
    __table_args__ = (
        CheckConstraint("version >= 1", name="ck_plan_version"),
        CheckConstraint("budget_minor IS NULL OR budget_minor >= 0", name="ck_plan_budget"),
        CheckConstraint(
            "status IN ('draft','in_review','approved','rejected','stale')",
            name="ck_plan_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    parent_plan_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("planning_runs.id", ondelete="SET NULL"), nullable=True
    )
    forecast_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("forecast_runs.id", ondelete="SET NULL"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    budget_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    stale_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_baseline: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    solver_used: Mapped[str] = mapped_column(String(64), default="unconstrained", nullable=False)
    is_feasible: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    infeasibility_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    unconstrained_cost_minor: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    funded_cost_minor: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    remaining_budget_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    scenario_inputs_json: Mapped[dict[str, Any]] = mapped_column(
        JSON_TYPE, default=dict, nullable=False
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    submitted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class RecommendationLine(Base):
    __tablename__ = "recommendation_lines"
    __table_args__ = (
        UniqueConstraint("org_id", "plan_id", "product_id", "location_id", name="uq_rec_org_plan_sku_loc"),
        CheckConstraint("horizon_days >= 1", name="ck_rec_horizon"),
        CheckConstraint(
            "override_qty IS NULL OR override_qty >= 0", name="ck_rec_override_qty"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("planning_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("products.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    location_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("locations.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("suppliers.id", ondelete="SET NULL"), nullable=True
    )
    available_stock: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    eligible_inbound: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    later_inbound: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    horizon_days: Mapped[int] = mapped_column(Integer, nullable=False)
    target_stock: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    raw_need: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    unconstrained_order_qty: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    recommended_order_qty: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    override_qty: Mapped[Decimal | None] = mapped_column(Numeric(18, 4), nullable=True)
    override_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    pack_size: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("1"), nullable=False
    )
    moq: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=Decimal("1"), nullable=False)
    unit_cost_minor: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    line_cost_minor: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    stock_cover_days: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    earliest_shortfall_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    uncovered_units: Mapped[Decimal] = mapped_column(
        Numeric(18, 4), default=Decimal("0"), nullable=False
    )
    latest_order_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status_flag: Mapped[str] = mapped_column(String(32), nullable=False)
    priority_score: Mapped[Decimal] = mapped_column(
        Numeric(14, 4), default=Decimal("0"), nullable=False
    )
    explanation_json: Mapped[dict[str, Any]] = mapped_column(
        JSON_TYPE, default=dict, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ReviewDecision(Base):
    __tablename__ = "review_decisions"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('submitted','approved','rejected','reopened','marked_stale')",
            name="ck_review_decision",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("planning_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    policy_rule: Mapped[str | None] = mapped_column(String(64), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PurchaseDraft(Base):
    __tablename__ = "purchase_drafts"
    __table_args__ = (
        UniqueConstraint("org_id", "draft_number", name="uq_pdraft_org_number"),
        CheckConstraint("total_cost_minor >= 0", name="ck_pdraft_total"),
        CheckConstraint(
            "status IN ('draft','approved','exported','cancelled')",
            name="ck_pdraft_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("planning_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("suppliers.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    location_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("locations.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    draft_number: Mapped[str] = mapped_column(String(128), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    total_cost_minor: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    lines_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON_TYPE, default=list, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (
        CheckConstraint("severity IN ('info','warning','critical')", name="ck_alert_severity"),
        CheckConstraint("status IN ('open','acknowledged','resolved')", name="ck_alert_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    alert_type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), default="warning", nullable=False)
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("products.id", ondelete="SET NULL"), nullable=True
    )
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("locations.id", ondelete="SET NULL"), nullable=True
    )
    reference_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reference_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="open", nullable=False)
    acknowledged_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    acknowledged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ExportRecord(Base):
    __tablename__ = "exports"
    __table_args__ = (
        CheckConstraint("export_type IN ('csv','xlsx','pdf')", name="ck_export_type"),
        CheckConstraint("byte_size >= 0", name="ck_export_byte_size"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    export_type: Mapped[str] = mapped_column(String(16), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(32), nullable=False)
    resource_id: Mapped[str] = mapped_column(String(128), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(128), nullable=False)
    storage_backend: Mapped[str] = mapped_column(String(32), default="local", nullable=False)
    storage_path: Mapped[str] = mapped_column(String(512), nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID_TYPE, primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(
        UUID_TYPE, ForeignKey("organisations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID_TYPE, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True
    )
    actor_label: Mapped[str] = mapped_column(String(200), default="system", nullable=False)
    action: Mapped[str] = mapped_column(String(128), index=True, nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    details_json: Mapped[dict[str, Any]] = mapped_column(
        JSON_TYPE, default=dict, nullable=False
    )
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
