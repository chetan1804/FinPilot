"""Let the migration/admin role manage the shared knowledge base (rows with user_id IS NULL).

documents/chunks use FORCE ROW LEVEL SECURITY, which also binds the table owner, and the app
role may only write its own user's rows. KB ingestion therefore runs as the admin role, and this
policy grants that role access to KB rows only, never to user rows.

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

TABLES = ("documents", "chunks")


def upgrade() -> None:
    for table in TABLES:
        op.execute(
            f"CREATE POLICY {table}_kb_admin ON public.{table} FOR ALL TO CURRENT_USER "
            f"USING (user_id IS NULL) WITH CHECK (user_id IS NULL)"
        )


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP POLICY IF EXISTS {table}_kb_admin ON public.{table}")
