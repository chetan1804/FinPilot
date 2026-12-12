"""Insurance check (ADR-0025): policies and a profile per user, RLS.

Revision ID: 0014
Revises: 0013
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

TABLES = ("insurance_policies", "insurance_profiles")


def upgrade() -> None:
    op.create_table(
        "insurance_policies",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("cover", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("premium", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("frequency", sa.String(length=12), nullable=False),
        sa.Column("next_due", sa.Date(), nullable=True),
        sa.Column("employer", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "kind IN ('term', 'health', 'life', 'accident')",
            name=op.f("ck_insurance_policies_valid_kind"),
        ),
        sa.CheckConstraint(
            "frequency IN ('monthly', 'quarterly', 'half_yearly', 'yearly')",
            name=op.f("ck_insurance_policies_valid_frequency"),
        ),
        sa.CheckConstraint("cover > 0 AND premium >= 0", name=op.f("ck_insurance_policies_amounts")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_insurance_policies_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_insurance_policies")),
    )
    op.create_index(
        op.f("ix_insurance_policies_user_id"), "insurance_policies", ["user_id"], unique=False
    )
    op.create_table(
        "insurance_profiles",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("annual_income", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("dependents", sa.Integer(), nullable=False),
        sa.Column("income_multiple", sa.Integer(), nullable=False),
        sa.Column("health_target", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "dependents BETWEEN 0 AND 20 AND income_multiple BETWEEN 1 AND 30 "
            "AND health_target > 0 AND (annual_income IS NULL OR annual_income >= 0)",
            name=op.f("ck_insurance_profiles_ranges"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_insurance_profiles_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_insurance_profiles")),
    )
    for table in TABLES:
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY {table}_owner ON public.{table} FOR ALL "
            "USING (user_id = app_current_user()) WITH CHECK (user_id = app_current_user())"
        )


def downgrade() -> None:
    op.drop_table("insurance_profiles")
    op.drop_index(op.f("ix_insurance_policies_user_id"), table_name="insurance_policies")
    op.drop_table("insurance_policies")
