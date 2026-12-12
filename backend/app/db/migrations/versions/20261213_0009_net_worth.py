"""Net worth (ADR-0020): assets and liabilities outside mutual funds, monthly snapshots, RLS.

Revision ID: 0009
Revises: 0008
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def _owner_policy(table: str) -> None:
    op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {table}_owner ON public.{table} FOR ALL "
        "USING (user_id = app_current_user()) WITH CHECK (user_id = app_current_user())"
    )


def upgrade() -> None:
    op.create_table(
        "net_worth_items",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("side", sa.String(length=10), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("rate_pct", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("emi", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("account_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "side IN ('asset', 'liability')", name=op.f("ck_net_worth_items_valid_side")
        ),
        sa.CheckConstraint("amount >= 0", name=op.f("ck_net_worth_items_nonnegative_amount")),
        sa.CheckConstraint(
            "rate_pct IS NULL OR (rate_pct >= 0 AND rate_pct <= 50)",
            name=op.f("ck_net_worth_items_rate"),
        ),
        sa.CheckConstraint("emi IS NULL OR emi > 0", name=op.f("ck_net_worth_items_positive_emi")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_net_worth_items_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name=op.f("fk_net_worth_items_account_id_accounts"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_net_worth_items")),
    )
    op.create_index(
        op.f("ix_net_worth_items_user_id"), "net_worth_items", ["user_id"], unique=False
    )
    op.create_table(
        "net_worth_snapshots",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("assets", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("liabilities", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_net_worth_snapshots_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "month", name=op.f("pk_net_worth_snapshots")),
    )
    _owner_policy("net_worth_items")
    _owner_policy("net_worth_snapshots")


def downgrade() -> None:
    op.drop_table("net_worth_snapshots")
    op.drop_index(op.f("ix_net_worth_items_user_id"), table_name="net_worth_items")
    op.drop_table("net_worth_items")
