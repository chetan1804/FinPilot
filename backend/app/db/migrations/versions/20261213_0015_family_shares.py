"""Family view (ADR-0026): one user shares a read-only summary with another.

Revision ID: 0015
Revises: 0014
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "family_shares",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("owner_id", sa.UUID(), nullable=False),
        sa.Column("viewer_id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint("owner_id <> viewer_id", name=op.f("ck_family_shares_not_self")),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name=op.f("fk_family_shares_owner_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["viewer_id"], ["users.id"], name=op.f("fk_family_shares_viewer_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_family_shares")),
        sa.UniqueConstraint("owner_id", "viewer_id", name="uq_family_shares_pair"),
    )  # fmt: skip
    op.create_index(op.f("ix_family_shares_owner_id"), "family_shares", ["owner_id"])
    op.create_index(op.f("ix_family_shares_viewer_id"), "family_shares", ["viewer_id"])
    op.execute("ALTER TABLE public.family_shares ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.family_shares FORCE ROW LEVEL SECURITY")
    # both sides see the share; only the owner creates it; either side removes it; no updates
    op.execute(
        "CREATE POLICY family_shares_read ON public.family_shares FOR SELECT "
        "USING (owner_id = app_current_user() OR viewer_id = app_current_user())"
    )
    op.execute(
        "CREATE POLICY family_shares_insert ON public.family_shares FOR INSERT "
        "WITH CHECK (owner_id = app_current_user())"
    )
    op.execute(
        "CREATE POLICY family_shares_delete ON public.family_shares FOR DELETE "
        "USING (owner_id = app_current_user() OR viewer_id = app_current_user())"
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_family_shares_viewer_id"), table_name="family_shares")
    op.drop_index(op.f("ix_family_shares_owner_id"), table_name="family_shares")
    op.drop_table("family_shares")
