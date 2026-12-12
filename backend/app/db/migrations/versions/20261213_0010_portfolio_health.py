"""Portfolio health (ADR-0021): scheme expense ratios and disclosed top holdings.
Shared reference data like mf_schemes and mf_navs: no RLS.

Revision ID: 0010
Revises: 0009
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "mf_schemes", sa.Column("expense_ratio_pct", sa.Numeric(precision=4, scale=2), nullable=True)
    )
    op.create_table(
        "mf_scheme_holdings",
        sa.Column("isin", sa.String(length=12), nullable=False),
        sa.Column("holding", sa.String(length=160), nullable=False),
        sa.Column("sector", sa.String(length=80), nullable=True),
        sa.Column("weight_pct", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.CheckConstraint(
            "weight_pct > 0 AND weight_pct <= 100",
            name=op.f("ck_mf_scheme_holdings_weight_range"),
        ),
        sa.ForeignKeyConstraint(
            ["isin"],
            ["mf_schemes.isin"],
            name=op.f("fk_mf_scheme_holdings_isin_mf_schemes"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("isin", "holding", name=op.f("pk_mf_scheme_holdings")),
    )


def downgrade() -> None:
    op.drop_table("mf_scheme_holdings")
    op.drop_column("mf_schemes", "expense_ratio_pct")
