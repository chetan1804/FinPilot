"""Goal planner (ADR-0022): plan assumptions on goals, funds set aside for goals, RLS.

Revision ID: 0011
Revises: 0010
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "goals",
        sa.Column("inflation_pct", sa.Numeric(4, 2), server_default="6", nullable=False),
    )
    op.add_column(
        "goals",
        sa.Column("expected_return_pct", sa.Numeric(4, 2), server_default="12", nullable=False),
    )
    op.add_column(
        "goals",
        sa.Column("step_up_pct", sa.Numeric(4, 2), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_goals_inflation_range"), "goals", "inflation_pct >= 0 AND inflation_pct <= 15"
    )
    op.create_check_constraint(
        op.f("ck_goals_return_range"),
        "goals",
        "expected_return_pct >= 0 AND expected_return_pct <= 30",
    )
    op.create_check_constraint(
        op.f("ck_goals_step_up_range"), "goals", "step_up_pct >= 0 AND step_up_pct <= 50"
    )
    op.create_table(
        "goal_funds",
        sa.Column("goal_id", sa.UUID(), nullable=False),
        sa.Column("isin", sa.String(length=12), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["goal_id"], ["goals.id"], name=op.f("fk_goal_funds_goal_id_goals"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_goal_funds_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("goal_id", "isin", name=op.f("pk_goal_funds")),
        sa.UniqueConstraint("user_id", "isin", name="uq_goal_funds_user_isin"),
    )
    op.create_index(op.f("ix_goal_funds_user_id"), "goal_funds", ["user_id"], unique=False)
    op.execute("ALTER TABLE public.goal_funds ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.goal_funds FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY goal_funds_owner ON public.goal_funds FOR ALL "
        "USING (user_id = app_current_user()) WITH CHECK (user_id = app_current_user())"
    )


def downgrade() -> None:
    op.drop_table("goal_funds")
    for name in ("step_up_range", "return_range", "inflation_range"):
        op.drop_constraint(op.f(f"ck_goals_{name}"), "goals", type_="check")
    for col in ("step_up_pct", "expected_return_pct", "inflation_pct"):
        op.drop_column("goals", col)
