# ADR-0029: One small server and small OpenAI models for the tester demo

- Status: Accepted
- Date: 2026-12-13

## Context

The public demo serves 5–10 testers who use it rarely, on a budget of $10–15 a month. The
Google Cloud setup (ADR-0015) runs Cloud SQL, Memorystore and a worker that is always on. That
costs about $100–200 a month even when nobody uses it. The local models need a GPU to answer
in reasonable time, and a GPU server costs hundreds a month.

## Decision

**Hosting: one small server running `deploy/vm/compose.yml`,** about €5 a month.
- The services are the same images as the local stack, plus Caddy for automatic HTTPS.
- Only Caddy publishes ports. Postgres, Redis (password-protected), Ollama and the API stay on
  the internal network.
- `gen-env.sh` writes random secrets into a private `.env`, so the production startup checks
  (ADR-0027) pass without manual secret handling.
- No automated backups: the data is synthetic, and it lives in a Docker volume that survives
  restarts and updates.

**AI: the `openai-mini` profile** (the default on the server).
- `gpt-4.1-nano` ($0.10 / $0.40 per million tokens) handles routing, the critic, memory and
  judging. `gpt-4.1-mini` ($0.40 / $1.60) handles analysis and receipts. That's about $0.005 per
  question.
- `text-embedding-3-small` produces embeddings at the 768 dimensions the database expects, so
  the server needs no local model at all.
- Both chat models are non-reasoning models, so the app's `temperature=0`, JSON-schema output
  and tool loop work unchanged. The `gpt-5` mini/nano models are reasoning models, with the
  same sampling and format restrictions as current Claude models, so they aren't used here.
- The request shapes (JSON-schema output, tools, embedding dimensions) and the cost
  calculation were checked against a local stand-in for the OpenAI API.

**Alternative: the `claude` profile.** Claude Haiku 5.5 for every chat task ($0.10 / $0.50, about
$0.002 a question), with embeddings on `nomic-embed-text` in a CPU-only Ollama container that
starts only with `COMPOSE_PROFILES=ollama`, because Anthropic has no embeddings model.

**Gateway changes for current Claude models:**
- **`sampling: false`:** the spec sends no `temperature`. Current Claude models reject any
  non-default sampling value with a 400, and the app asks for `temperature=0` in several
  places.
- **`structured: prompt`:** `structured()` keeps the JSON schema in the system instruction and
  relies on the existing parse-and-repair loop. It doesn't send `response_format`, which
  LiteLLM 1.113 turns into the deprecated `output_format` field.
- **Thinking off at low effort** (`extra_body`) for Haiku. The specialist tool loop resends
  assistant turns in OpenAI format, without Claude's thinking blocks, which Claude can reject.
  With thinking off there is nothing to resend. It is also cheaper and faster for routing and
  short answers. The loop already accepts a tool call written as text.
- **The `anthropic` profile** (Sonnet 5.5 for analysis and receipts) gets the same fixes; its
  Sonnet specs turn thinking off with `between_tools`. The router's local Ollama fallback is
  gone, because the server has no chat model.

The request shape was checked against a local stand-in for the Messages API: no temperature,
no `output_format`, thinking disabled, effort low, tools passed. Cost is computed from
LiteLLM's price table.

## Consequences

- Neither cloud profile has been **evaluated against the live API** yet; that needs a key.
  Running the routing and guardrails suites live costs a few cents. Routing accuracy may differ
  from the local 3B router, so do that run before relying on it.
- The embedding provider is fixed once data exists: vectors from different models aren't
  comparable. Changing it later means re-embedding the knowledge base and transactions.
- A single server has no failover. Updates and restarts mean a minute or two of downtime.
  That's acceptable for testers.
- The Google Cloud Terraform stays the path for real traffic.
