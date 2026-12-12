"""Tax saver (ADR-0019): per-year tax profile and the user's own deduction entries, under RLS.

Revision ID: 0008
Revises: 0007
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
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
        "tax_profiles",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("fy", sa.String(length=7), nullable=False),
        sa.Column("annual_salary", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("parents_senior", sa.Boolean(), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "annual_salary IS NULL OR annual_salary >= 0",
            name=op.f("ck_tax_profiles_nonnegative_salary"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_tax_profiles_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("user_id", "fy", name=op.f("pk_tax_profiles")),
    )
    op.create_table(
        "tax_entries",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("fy", sa.String(length=7), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("section", sa.String(length=12), nullable=True),
        sa.Column("label", sa.String(length=160), nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("source_key", sa.String(length=80), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint("kind IN ('manual', 'exclude')", name=op.f("ck_tax_entries_valid_kind")),
        sa.CheckConstraint(
            "(kind = 'manual' AND section IS NOT NULL AND amount > 0) OR "
            "(kind = 'exclude' AND source_key IS NOT NULL)",
            name=op.f("ck_tax_entries_shape"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_tax_entries_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tax_entries")),
    )
    op.create_index("ix_tax_entries_user_fy", "tax_entries", ["user_id", "fy"])
    _owner_policy("tax_profiles")
    _owner_policy("tax_entries")


def downgrade() -> None:
    op.drop_index("ix_tax_entries_user_fy", table_name="tax_entries")
    op.drop_table("tax_entries")
    op.drop_table("tax_profiles")
