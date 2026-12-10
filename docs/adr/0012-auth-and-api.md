# ADR-0012: JWT auth (access + rotating refresh), argon2, per-user rate limits

- Status: Proposed
- Date: 2026-12-10

## Decision
- Access token 15 min (HS256 locally; key from Secret Manager in cloud). Refresh token 14 days, rotating, stored hashed in `refresh_tokens` with reuse detection (revoke the family on reuse).
- `argon2-cffi` via `pwdlib`.
- Redis sliding-window rate limits per user and per route class (chat is stricter).
- The MCP server authenticates with a personal access token (hashed in DB, scoped, revocable) mapped to a user, so the same RLS applies.
