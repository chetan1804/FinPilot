"""Taxes rule: a bare 'gst' no longer implies a tax payment (GST on a fee is part of the fee).

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = r"\b(gst|income tax|tds|advance tax)\b"
NEW = r"\b(gst (payment|challan)|income tax|tds|advance tax|challan 28[01])\b"


def upgrade() -> None:
    op.execute(
        sa.text("UPDATE category_rules SET pattern = :new WHERE pattern = :old AND user_id IS NULL")
        .bindparams(new=NEW, old=OLD)
    )


def downgrade() -> None:
    op.execute(
        sa.text("UPDATE category_rules SET pattern = :old WHERE pattern = :new AND user_id IS NULL")
        .bindparams(new=NEW, old=OLD)
    )
