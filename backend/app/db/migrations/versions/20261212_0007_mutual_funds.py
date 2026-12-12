"""Mutual fund portfolio (ADR-0017): schemes, NAVs and each user's fund transactions.

``mf_schemes`` and ``mf_navs`` are shared reference data (like ``fx_rates``): no RLS, filled
from the AMFI NAV file and from imported statements. ``mf_transactions`` is user data under the
usual owner policy. The app role already gets DML on new tables through the default privileges
set in 0002.

Revision ID: 0007
Revises: 0006
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

TXN_TYPES = (
    "purchase",
    "sip",
    "redemption",
    "switch_in",
    "switch_out",
    "dividend_reinvest",
    "dividend_payout",
)
SOURCES = ("cas", "csv", "seed")


def upgrade() -> None:
    op.create_table(
        "mf_schemes",
        sa.Column("isin", sa.String(length=12), nullable=False),
        sa.Column("amfi_code", sa.String(length=10), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("amc", sa.String(length=120), nullable=True),
        sa.Column("category", sa.String(length=120), nullable=True),
        sa.Column("asset_class", sa.String(length=10), nullable=False),
        sa.Column("plan", sa.String(length=10), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.PrimaryKeyConstraint("isin", name=op.f("pk_mf_schemes")),
    )
    op.create_index(op.f("ix_mf_schemes_amfi_code"), "mf_schemes", ["amfi_code"])

    op.create_table(
        "mf_navs",
        sa.Column("isin", sa.String(length=12), nullable=False),
        sa.Column("nav_date", sa.Date(), nullable=False),
        sa.Column("nav", sa.Numeric(precision=16, scale=4), nullable=False),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.CheckConstraint("nav > 0", name=op.f("ck_mf_navs_positive_nav")),
        sa.ForeignKeyConstraint(
            ["isin"], ["mf_schemes.isin"], name=op.f("fk_mf_navs_isin_mf_schemes"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("isin", "nav_date", name=op.f("pk_mf_navs")),
    )

    txn_type = postgresql.ENUM(*TXN_TYPES, name="mf_txn_type", create_type=False)
    source = postgresql.ENUM(*SOURCES, name="mf_source", create_type=False)
    txn_type.create(op.get_bind(), checkfirst=True)
    source.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "mf_transactions",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("isin", sa.String(length=12), nullable=False),
        sa.Column("folio", sa.String(length=40), nullable=False),
        sa.Column("txn_date", sa.Date(), nullable=False),
        sa.Column("txn_type", txn_type, nullable=False),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("units", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("nav", sa.Numeric(precision=16, scale=4), nullable=False),
        sa.Column("source", source, nullable=False),
        sa.Column("import_hash", sa.String(length=64), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint("amount >= 0", name=op.f("ck_mf_transactions_nonnegative_amount")),
        sa.CheckConstraint("nav > 0", name=op.f("ck_mf_transactions_positive_nav")),
        sa.ForeignKeyConstraint(
            ["isin"], ["mf_schemes.isin"], name=op.f("fk_mf_transactions_isin_mf_schemes")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_mf_transactions_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mf_transactions")),
        sa.UniqueConstraint("user_id", "import_hash", name="uq_mf_transactions_user_import_hash"),
    )
    op.create_index(
        "ix_mf_transactions_user_isin_date", "mf_transactions", ["user_id", "isin", "txn_date"]
    )

    op.execute("ALTER TABLE public.mf_transactions ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.mf_transactions FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY mf_transactions_owner ON public.mf_transactions FOR ALL "
        "USING (user_id = app_current_user()) WITH CHECK (user_id = app_current_user())"
    )


def downgrade() -> None:
    op.drop_table("mf_transactions")
    op.drop_table("mf_navs")
    op.drop_index(op.f("ix_mf_schemes_amfi_code"), table_name="mf_schemes")
    op.drop_table("mf_schemes")
    op.execute("DROP TYPE IF EXISTS mf_txn_type")
    op.execute("DROP TYPE IF EXISTS mf_source")
