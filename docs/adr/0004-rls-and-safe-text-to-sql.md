# ADR-0004: Row-Level Security for tenancy; Text-to-SQL restricted to RLS views via a read-only role

- Status: Proposed
- Date: 2026-12-10

## Context
LLM-generated SQL and multi-user data put tenant isolation at risk. A prompt like "only query your own user's data" is not a control.

## Decision
- Every user-owned table has `ENABLE` + `FORCE ROW LEVEL SECURITY` with policy `user_id = current_setting('app.user_id', true)::uuid`. The app connects as a non-owner role `finpilot_app`. Each request's session runs `SET LOCAL app.user_id = :uid` at transaction start, inside the session dependency.
- Text-to-SQL runs as `finpilot_readonly`, which only has `SELECT` on schema `analytics` views (`security_invoker = true`, so base-table RLS applies). It has no access to `public`, `pg_catalog` functions beyond the defaults, or the `langgraph` schema.
- The `sqlglot` validator is the first line (better errors, cheap rejection). The DB role and RLS are the real boundary. Both are tested independently: the validator gets an adversarial corpus, and the DB gets "bypass validator, run malicious SQL as readonly role, assert isolation".
- `statement_timeout=3s`, `default_transaction_read_only=on`, and a result row cap.

## Consequences
+ A validator bug cannot leak another user's data.
− Every DB session must set the GUC. A missing GUC yields zero rows (fail closed), and a test asserts this.
