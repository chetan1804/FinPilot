"""Upcoming payments (ADR-0024): the day of the month a loan's EMI is debited.

Revision ID: 0013
Revises: 0012
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("net_worth_items", sa.Column("emi_day", sa.Integer(), nullable=True))
    op.create_check_constraint(
        op.f("ck_net_worth_items_emi_day_range"),
        "net_worth_items",
        "emi_day IS NULL OR emi_day BETWEEN 1 AND 31",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_net_worth_items_emi_day_range"), "net_worth_items", type_="check")
    op.drop_column("net_worth_items", "emi_day")
