# ADR-0010: Observability: structlog, OpenTelemetry over OTLP, Prometheus, and llm_calls as the cost ledger

- Status: Accepted (amended during Phase 8, see below)
- Date: 2026-12-10

## Decision
- `TRACING_BACKEND=langfuse|langsmith|none`. Default is Langfuse because it is self-hostable in compose (profile `obs`), which keeps "no API keys" true.
- OTel spans for HTTP, DB, Redis, graph nodes and tools. OTLP export is configurable; on GCP it goes to Cloud Trace.
- All LLM payloads sent to tracing backends pass through PII redaction first.
- Cost/tokens are written to `llm_calls` as the source of truth for the admin page. Prometheus counters mirror them for dashboards.

## Amendment (Phase 8, as built)

- **One tracing path: OpenTelemetry over OTLP/HTTP.** The SDK is configured in
  `app/observability/tracing.py` and stays off unless an exporter is set:
  - `OTEL_EXPORTER_OTLP_ENDPOINT` sends to any collector (Jaeger, Tempo, Cloud Trace through a
    collector).
  - Langfuse keys send to Langfuse's native OTLP endpoint (`<host>/api/public/otel`), with
    Basic auth built from the key pair.
  - No Langfuse or LangSmith SDK is installed, which removes the `TRACING_BACKEND` switch and two
    heavy dependencies. LangSmith also accepts OTLP if someone needs it.
- **Spans:**
  - FastAPI requests and outgoing httpx calls are instrumented automatically (probes and
    `/metrics` are excluded).
  - Each agent node gets an `agent.<node>` span, each tool a `tool <name>` span with
    ok/attempts/error.
  - Each LLM call gets a `chat <model>` span with OTel GenAI attributes (`gen_ai.request.model`,
    `gen_ai.usage.input_tokens`, ...) plus `finpilot.task` and `finpilot.agent`.
  - A fallback chain shows as sibling spans, the failed ones marked ERROR.
- **No prompt or answer text in spans.** Spans carry metadata only. That is stricter than "redact
  before export" and needs no redactor on the hot path.
- **Admin usage dashboard:**
  - `GET /admin/usage?days=N` aggregates `llm_calls` by day, by task and model, and by agent:
    calls, error rate, cache-hit rate, tokens, cost, p50/p95 latency, plus recent errors.
  - The web page is `/admin`; its nav link appears only for admins.
  - Cross-user reads go through a dedicated RLS policy, `llm_calls_admin_read` (migration
    0006), granted only to users with `is_admin`. Every other table keeps strict per-user RLS.
- **`/metrics`** is open locally and requires `METRICS_TOKEN` (bearer) when set. The cloud
  deployment always sets it.
