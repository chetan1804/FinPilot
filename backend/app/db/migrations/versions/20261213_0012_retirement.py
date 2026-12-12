"""Retirement planner (ADR-0023): one plan per user, RLS.

Revision ID: 0012
Revises: 0011
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "retirement_plans",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("birth_year", sa.Integer(), nullable=False),
        sa.Column("retire_age", sa.Integer(), nullable=False),
        sa.Column("life_expectancy", sa.Integer(), nullable=False),
        sa.Column("monthly_expenses", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("inflation_pct", sa.Numeric(4, 2), nullable=False),
        sa.Column("pre_return_pct", sa.Numeric(4, 2), nullable=False),
        sa.Column("post_return_pct", sa.Numeric(4, 2), nullable=False),
        sa.Column("step_up_pct", sa.Numeric(4, 2), nullable=False),
        sa.Column("monthly_contribution", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("isins", postgresql.ARRAY(sa.String(length=12)), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "birth_year BETWEEN 1920 AND 2015", name=op.f("ck_retirement_plans_birth_year_range")
        ),
        sa.CheckConstraint(
            "retire_age BETWEEN 30 AND 80 AND life_expectancy BETWEEN retire_age + 1 AND 105",
            name=op.f("ck_retirement_plans_ages"),
        ),
        sa.CheckConstraint(
            "inflation_pct BETWEEN 0 AND 15 AND pre_return_pct BETWEEN 0 AND 30 "
            "AND post_return_pct BETWEEN 0 AND 20 AND step_up_pct BETWEEN 0 AND 50",
            name=op.f("ck_retirement_plans_rates"),
        ),
        sa.CheckConstraint(
            "monthly_contribution >= 0", name=op.f("ck_retirement_plans_nonnegative_contribution")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_retirement_plans_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_retirement_plans")),
    )
    op.execute("ALTER TABLE public.retirement_plans ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.retirement_plans FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY retirement_plans_owner ON public.retirement_plans FOR ALL "
        "USING (user_id = app_current_user()) WITH CHECK (user_id = app_current_user())"
    )


def downgrade() -> None:
    op.drop_table("retirement_plans")
