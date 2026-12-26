"""Enable PostgreSQL Row-Level Security and auth.uid() tenant policies.

Revision ID: 0002_rls_policies
Revises: 0001_initial_schema
Create Date: 2026-12-26 15:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "0002_rls_policies"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None

ORG_SCOPED_TABLES = (
    "alerts",
    "async_jobs",
    "audit_events",
    "backorders",
    "backtest_metrics",
    "exports",
    "external_connections",
    "external_mappings",
    "forecast_predictions",
    "forecast_runs",
    "import_batches",
    "import_row_issues",
    "inventory_movements",
    "invitations",
    "locations",
    "order_lines",
    "orders",
    "planning_runs",
    "po_lines",
    "po_receipts",
    "products",
    "purchase_drafts",
    "purchase_orders",
    "recommendation_lines",
    "reservations",
    "returns",
    "review_decisions",
    "sku_unit_mappings",
    "stock_policies",
    "stock_snapshots",
    "supplier_products",
    "suppliers",
    "sync_cursors",
)

ALL_RLS_TABLES = ("organisations", "profiles", "memberships", *ORG_SCOPED_TABLES)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    for table in ALL_RLS_TABLES:
        op.execute(sa.text(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY'))

    has_auth_uid = bind.execute(
        sa.text(
            "SELECT EXISTS ("
            "SELECT 1 FROM pg_proc p JOIN pg_namespace n ON p.pronamespace = n.oid "
            "WHERE n.nspname = 'auth' AND p.proname = 'uid'"
            ")"
        )
    ).scalar()

    if not has_auth_uid:
        return

    op.execute(
        sa.text(
            'DROP POLICY IF EXISTS "profiles_self_access" ON "profiles"; '
            'CREATE POLICY "profiles_self_access" ON "profiles" '
            "FOR ALL USING (id = auth.uid()) WITH CHECK (id = auth.uid())"
        )
    )
    op.execute(
        sa.text(
            'DROP POLICY IF EXISTS "organisations_member_access" ON "organisations"; '
            'CREATE POLICY "organisations_member_access" ON "organisations" '
            "FOR SELECT USING ("
            "EXISTS (SELECT 1 FROM memberships m WHERE m.org_id = organisations.id "
            "AND m.user_id = auth.uid() AND m.status = 'active')"
            ")"
        )
    )
    op.execute(
        sa.text(
            'DROP POLICY IF EXISTS "memberships_member_access" ON "memberships"; '
            'CREATE POLICY "memberships_member_access" ON "memberships" '
            "FOR SELECT USING (user_id = auth.uid())"
        )
    )

    for table in ORG_SCOPED_TABLES:
        policy_name = f"{table}_tenant_isolation"
        op.execute(
            sa.text(
                f'DROP POLICY IF EXISTS "{policy_name}" ON "{table}"; '
                f'CREATE POLICY "{policy_name}" ON "{table}" '
                "FOR ALL USING ("
                f"EXISTS (SELECT 1 FROM memberships m WHERE m.org_id = {table}.org_id "
                "AND m.user_id = auth.uid() AND m.status = 'active')"
                ") WITH CHECK ("
                f"EXISTS (SELECT 1 FROM memberships m WHERE m.org_id = {table}.org_id "
                "AND m.user_id = auth.uid() AND m.status = 'active')"
                ")"
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return

    op.execute(sa.text('DROP POLICY IF EXISTS "profiles_self_access" ON "profiles"'))
    op.execute(sa.text('DROP POLICY IF EXISTS "organisations_member_access" ON "organisations"'))
    op.execute(sa.text('DROP POLICY IF EXISTS "memberships_member_access" ON "memberships"'))

    for table in ORG_SCOPED_TABLES:
        op.execute(sa.text(f'DROP POLICY IF EXISTS "{table}_tenant_isolation" ON "{table}"'))

    for table in ALL_RLS_TABLES:
        op.execute(sa.text(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY'))
