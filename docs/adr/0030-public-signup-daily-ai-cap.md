# ADR-0030: Public sign-up with a daily AI cost cap per account

- Status: Accepted
- Date: 2026-12-14
- Amends: ADR-0027 (invite-only sign-up in production)

## Context

The site at netfinmantra.com is opening to the public instead of a fixed list of testers.
ADR-0027 made production refuse open sign-up, because any new account could spend the
operator's model budget. The welcome page also described the project to developers (stack,
eval scores) rather than the product to its users, and the demo accounts seeded for testers no
longer belong on a public site.

## Decision

1. **Open sign-up needs a daily AI cap.** `AI_DAILY_BUDGET_USD` sets the most one account's AI
   calls may cost per UTC day. Production accepts `REGISTRATION=open` only when it's set; the
   other modes (`allowlist`, `closed`) are unchanged.
2. **Where the cap applies.** Chat messages and receipt scans, the two requests that start model
   calls on demand, check the account's cost in `llm_calls` since midnight UTC before running.
   At or over the cap they return 429 `daily_ai_limit` with a message saying when it resets.
   Approving a pending action isn't capped, so a user can always finish what they started.
   Every other page works without limits.
3. **The VM deploy defaults** to `REGISTRATION=open`, `AI_DAILY_BUDGET_USD=0.50` (about 100
   questions on `openai-mini`) and `SEED_DEMO=false`.
4. **The welcome page describes the product:** what it does, how it works, the features,
   privacy, an FAQ, a disclaimer that it isn't a SEBI-registered investment adviser, and a
   copyright notice. The stack and eval results stay in the README and docs.

## Consequences

- A single account can't spend more than the cap per day, but the number of accounts isn't
  limited. The model provider's monthly budget limit remains the backstop for the total, and the
  deploy guide says to set it.
- The cap is checked before a request and the request's own cost isn't known in advance, so an
  account can go over by at most one request (the per-request budget, `AGENT_MAX_COST_USD`,
  bounds that).
- Background work (memory extraction, embeddings) isn't counted against the cap; it's small and
  follows from capped requests.
