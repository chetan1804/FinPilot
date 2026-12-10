"""Let admin users read every llm_calls row (usage dashboard).

llm_calls holds call metadata only (task, model, tokens, cost, latency, outcome), never prompt
or answer text. Ordinary users keep seeing only their own rows; the policy adds cross-user read
for users flagged ``is_admin``. The subquery reads the caller's own users row, which RLS on
users already permits.

Revision ID: 0006
Revises: 0005
"""

from __future__ import annotations

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE POLICY llm_calls_admin_read ON public.llm_calls FOR SELECT USING ("
        "EXISTS (SELECT 1 FROM public.users u WHERE u.id = app_current_user() AND u.is_admin))"
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS llm_calls_admin_read ON public.llm_calls")
