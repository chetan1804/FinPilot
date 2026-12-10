# ADR-0014: Next.js App Router frontend consuming typed SSE events; generative UI from tool `ui` payloads

- Status: Proposed
- Date: 2026-12-10

## Decision
- Next.js (App Router, TS, Tailwind, shadcn/ui, Recharts). Talks to FastAPI directly (no BFF), with auth tokens in httpOnly cookies set by API routes on the same site.
- A custom SSE client parses the event types defined in ARCHITECTURE §12. TypeScript types are generated from the backend OpenAPI schema (`openapi-typescript`) to avoid drift.
- Tool `ui` payloads map to a component registry (`bar_chart`, `line_chart`, `table`, `stat`, `proposal_card`). Unknown types fall back to JSON in a code block.
- Playwright e2e runs against compose with the backend in replay mode.
