"""Row-Level Security, role grants and the analytics views used by Text-to-SQL.

See docs/adr/0004-rls-and-safe-text-to-sql.md.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_ROLE = "finpilot_app"
READONLY_ROLE = "finpilot_readonly"

OWNED = (
    "accounts",
    "transactions",
    "import_batches",
    "category_corrections",
    "budgets",
    "goals",
    "memories",
    "threads",
    "action_proposals",
)
SHARED = ("categories", "category_rules", "documents", "chunks")
# Base tables the read-only role may read *through* the security_invoker views (RLS still applies).
READONLY_BASE = ("transactions", "categories", "accounts", "budgets", "goals")

VIEWS: dict[str, tuple[str, str, dict[str, str]]] = {
    "v_transactions": (
        """
        SELECT t.id AS transaction_id,
               t.posted_at,
               date_trunc('month', t.posted_at)::date AS month,
               t.amount,
               abs(t.amount) AS abs_amount,
               CASE WHEN t.amount < 0 THEN 'debit' ELSE 'credit' END AS direction,
               t.currency,
               t.merchant_norm AS merchant,
               t.description_raw AS description,
               coalesce(c.name, 'Uncategorized') AS category,
               coalesce(c.kind::text, 'expense') AS category_kind,
               a.name AS account,
               t.source::text AS source
          FROM public.transactions t
          JOIN public.accounts a ON a.id = t.account_id
          LEFT JOIN public.categories c ON c.id = t.category_id
        """,
        "One row per transaction of the current user.",
        {
            "transaction_id": "Unique id of the transaction (cite this).",
            "posted_at": "Date the transaction was posted (DATE).",
            "month": "First day of the posting month (DATE), for monthly grouping.",
            "amount": "Signed amount: negative = money spent (debit), positive = money received.",
            "abs_amount": "Absolute value of amount. Use with direction='debit' for spend.",
            "direction": "'debit' (money out) or 'credit' (money in).",
            "currency": "ISO currency code, usually INR.",
            "merchant": "Normalised merchant name, lower-case (e.g. 'swiggy', 'netflix').",
            "description": "Raw bank narration.",
            "category": "Category name, e.g. 'Food & Dining', 'Groceries', 'Subscriptions'.",
            "category_kind": "'expense', 'income' or 'transfer'. Exclude 'transfer' from spend.",
            "account": "Account name.",
            "source": "'csv', 'receipt' or 'manual'.",
        },
    ),
    "v_monthly_category_spend": (
        """
        SELECT date_trunc('month', t.posted_at)::date AS month,
               coalesce(c.name, 'Uncategorized') AS category,
               sum(-t.amount) AS total_spent,
               count(*) AS txn_count
          FROM public.transactions t
          LEFT JOIN public.categories c ON c.id = t.category_id
         WHERE t.amount < 0 AND coalesce(c.kind::text, 'expense') = 'expense'
         GROUP BY 1, 2
        """,
        "Monthly spend per expense category (debits only, transfers excluded).",
        {
            "month": "First day of the month (DATE).",
            "category": "Expense category name.",
            "total_spent": "Total spent in that category and month (positive number).",
            "txn_count": "Number of debit transactions.",
        },
    ),
    "v_budgets": (
        """
        SELECT b.id AS budget_id,
               coalesce(c.name, 'Overall') AS category,
               b.amount,
               b.period,
               b.starts_on
          FROM public.budgets b
          LEFT JOIN public.categories c ON c.id = b.category_id
        """,
        "The current user's budgets.",
        {
            "budget_id": "Budget id.",
            "category": "Category the budget applies to, or 'Overall'.",
            "amount": "Budget limit per period.",
            "period": "'monthly', 'weekly' or 'yearly'.",
            "starts_on": "First month the budget applies (DATE).",
        },
    ),
    "v_goals": (
        """
        SELECT g.id AS goal_id, g.name, g.target_amount, g.saved_amount, g.target_date
          FROM public.goals g
        """,
        "The current user's savings goals.",
        {
            "goal_id": "Goal id.",
            "name": "Goal name.",
            "target_amount": "Amount to save.",
            "saved_amount": "Amount saved so far.",
            "target_date": "Target date (DATE), may be null.",
        },
    ),
}


def _owner_policy(table: str) -> str:
    return (
        f"CREATE POLICY {table}_owner ON public.{table} FOR ALL "
        f"USING (user_id = app_current_user()) WITH CHECK (user_id = app_current_user())"
    )


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION app_current_user() RETURNS uuid
        LANGUAGE sql STABLE AS
        $$ SELECT NULLIF(current_setting('app.user_id', true), '')::uuid $$
        """
    )

    # --- app role: DML on everything in public, subject to RLS.
    op.execute(f"GRANT USAGE ON SCHEMA public TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE}")
    op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE}")
    op.execute(
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {APP_ROLE}"
    )
    op.execute(f"GRANT EXECUTE ON FUNCTION app_current_user() TO {APP_ROLE}, {READONLY_ROLE}")

    # --- RLS
    for table in (*OWNED, *SHARED, "llm_calls"):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
    for table in OWNED:
        op.execute(_owner_policy(table))
    for table in SHARED:
        op.execute(
            f"CREATE POLICY {table}_read ON public.{table} FOR SELECT "
            f"USING (user_id IS NULL OR user_id = app_current_user())"
        )
        for action in ("INSERT", "UPDATE", "DELETE"):
            clause = (
                "WITH CHECK (user_id = app_current_user())"
                if action == "INSERT"
                else "USING (user_id = app_current_user())"
            )
            op.execute(
                f"CREATE POLICY {table}_{action.lower()} ON public.{table} FOR {action} {clause}"
            )
    op.execute(
        "CREATE POLICY llm_calls_owner_read ON public.llm_calls FOR SELECT "
        "USING (user_id = app_current_user())"
    )
    op.execute(
        "CREATE POLICY llm_calls_insert ON public.llm_calls FOR INSERT "
        "WITH CHECK (user_id IS NULL OR user_id = app_current_user())"
    )

    # --- analytics views (security_invoker: the caller's RLS applies)
    op.execute("CREATE SCHEMA IF NOT EXISTS analytics")
    for name, (sql, comment, columns) in VIEWS.items():
        op.execute(
            f"CREATE VIEW analytics.{name} WITH (security_invoker = true, security_barrier = true) "
            f"AS {sql}"
        )
        op.execute(f"COMMENT ON VIEW analytics.{name} IS '{comment.replace("'", "''")}'")
        for column, text in columns.items():
            escaped = text.replace("'", "''")
            op.execute(f"COMMENT ON COLUMN analytics.{name}.{column} IS '{escaped}'")

    # --- read-only Text-to-SQL role: analytics views only (+ base tables the views read).
    op.execute(f"REVOKE ALL ON SCHEMA public FROM {READONLY_ROLE}")
    op.execute(f"GRANT USAGE ON SCHEMA public TO {READONLY_ROLE}")
    op.execute(f"GRANT USAGE ON SCHEMA analytics TO {READONLY_ROLE}, {APP_ROLE}")
    op.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA analytics TO {READONLY_ROLE}, {APP_ROLE}")
    for table in READONLY_BASE:
        op.execute(f"GRANT SELECT ON public.{table} TO {READONLY_ROLE}")
    op.execute(f"ALTER ROLE {READONLY_ROLE} SET default_transaction_read_only = on")
    op.execute(f"ALTER ROLE {READONLY_ROLE} SET statement_timeout = '3s'")


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS analytics CASCADE")
    for table in (*OWNED, *SHARED, "llm_calls"):
        op.execute(f"ALTER TABLE public.{table} DISABLE ROW LEVEL SECURITY")
        op.execute(
            f"DO $$ DECLARE p record; BEGIN FOR p IN SELECT policyname FROM pg_policies "
            f"WHERE tablename = '{table}' LOOP EXECUTE format('DROP POLICY %I ON public.{table}', "
            f"p.policyname); END LOOP; END $$"
        )
    op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {APP_ROLE}, {READONLY_ROLE}")
    op.execute("DROP FUNCTION IF EXISTS app_current_user()")
