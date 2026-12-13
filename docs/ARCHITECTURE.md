# NetFinMantra — Architecture

Status: **Draft for approval** (step 0). Decisions are recorded as ADRs in [`docs/adr/`](adr/).

NetFinMantra is an agentic personal-finance assistant. Users import transactions (bank CSVs, receipts, manual entries) and ask questions in natural language. Every number in an answer comes from a deterministic tool and cites its source, and every write needs explicit user confirmation.

---

## 1. Design principles

1. **The LLM decides *what* to compute. Code does the computing.** Arithmetic, aggregation, forecasting and anomaly scoring are deterministic Python/SQL. The LLM picks tools and writes prose, and a grounding check verifies every number it outputs ([ADR-0005](adr/0005-numeric-grounding.md)).
2. **Authorization lives in the database, not the prompt.** Postgres Row-Level Security scopes every query, LLM-generated SQL included, to the authenticated user ([ADR-0004](adr/0004-rls-and-safe-text-to-sql.md)).
3. **Use the cheapest technique that works.** Rules and kNN categorize most transactions; the LLM only handles the long tail ([ADR-0007](adr/0007-hybrid-categorization.md)).
4. **Every AI component is measurable.** Each agent, prompt and retriever has an eval with a CI threshold ([ADR-0011](adr/0011-evaluation-strategy.md)).
5. **Free and local by default.** `docker compose up` plus host Ollama runs everything with no API keys ([ADR-0002](adr/0002-litellm-gateway-and-model-routing.md)).

---

## 2. System context

```mermaid
flowchart LR
    U[User / Browser] -->|HTTPS, SSE| WEB[Next.js web]
    WEB -->|REST + SSE| API[FastAPI api]
    CD[Claude Desktop / other agents] -->|MCP stdio/HTTP + token| MCP[finpilot-mcp]
    MCP --> SVC
    API --> SVC[Services layer]
    SVC --> AG[LangGraph agent graph]
    AG --> TOOLS[Typed tools]
    TOOLS --> SVC
    SVC --> REPO[Repositories]
    REPO --> PG[(Postgres 16 + pgvector<br/>RLS)]
    API --> RD[(Redis<br/>cache · rate limit · ARQ)]
    WK[ARQ worker] --> RD
    WK --> SVC
    AG --> GW[LLM gateway<br/>LiteLLM]
    GW --> OL[Ollama - host]
    GW --> CLOUD[OpenAI · Anthropic · Bedrock · Gemini/Vertex · Groq]
    AG --> GR[Guardrail provider]
    API --> OBS[Observability<br/>OTel/OTLP → Jaeger · Langfuse · Cloud Trace<br/>Prometheus · structlog]
```

### Runtime containers (`docker compose`)

| Service  | Image / process                          | Purpose |
|----------|------------------------------------------|---------|
| `api`    | FastAPI + Uvicorn (multi-stage image)    | REST, SSE chat, auth, OpenAPI |
| `worker` | ARQ worker (same image, other entrypoint) | ingestion, embeddings, categorization, memory extraction, anomaly scans |
| `postgres` | `pgvector/pgvector:pg16`               | OLTP data, vectors, FTS, LangGraph checkpoints |
| `redis`  | `redis:7`                                | semantic cache, rate limits, job queue |
| `web`    | Next.js standalone build                 | UI |
| `ollama` (profile `ollama-docker`) | `ollama/ollama`  | only for Linux/GPU hosts; on macOS use host Ollama ([ADR-0002](adr/0002-litellm-gateway-and-model-routing.md)) |

---

## 3. Backend layout

```
backend/
  app/
    api/            # FastAPI routers. Parsing, auth deps, response models only
    services/       # business logic; the only layer tools call
    repositories/   # SQLAlchemy 2.0 async; one per aggregate
    db/             # models, session (sets RLS GUC), Alembic migrations
    agents/         # LangGraph graph, nodes, state, limits
    tools/          # typed tool wrappers (Pydantic in/out) -> services
    rag/            # ingestion, chunking, hybrid retrieval, reranking
    ml/             # categorizer, anomalies, forecast, recurring detection
    guardrails/     # GuardrailProvider interface + providers (NeMo, Bedrock, local)
    llm/            # LiteLLM gateway, routing, cost, semantic cache
    memory/         # long-term memory store + extraction
    sql/            # Text-to-SQL: schema RAG, sqlglot validator, executor
    mcp/            # finpilot-mcp server
    observability/  # logging, tracing, metrics, callback handlers
    prompts/        # Jinja2 templates: <agent>/<name>.v<N>.j2 + metadata
    workers/        # ARQ task definitions
    core/           # settings, security (JWT/argon2), errors, money types
  tests/{unit,integration,agent,cassettes}
  evals/            # datasets, runners, thresholds.yaml, baselines/
config/models.yaml  # task -> model chain
web/                # Next.js app
infra/terraform/    # GCP Cloud Run + Cloud SQL
```

Dependency rule: `api → services → repositories`. `agents → tools → services`. Nothing imports `api`. An import-linter contract checked in `make check` enforces it.

---

## 4. Data model (core tables)

All user-owned tables carry `user_id` and have an RLS policy `user_id = current_setting('app.user_id')::uuid`.

| Table | Key columns |
|-------|-------------|
| `users` | id, email, password_hash (argon2), base_currency (default INR) |
| `accounts` | id, user_id, name, institution, currency |
| `transactions` | id, user_id, account_id, posted_at, amount `NUMERIC(14,2)`, currency, description_raw, merchant_norm, category_id, category_source (`rule`/`knn`/`llm`/`user`), category_confidence, source (`csv`/`receipt`/`manual`), import_hash (unique per user, for idempotent import), embedding `vector(768)` |
| `categories` | id, user_id (nullable = system), name, parent_id |
| `category_corrections` | user_id, transaction_id, from_category, to_category, created_at — the categorizer's few-shot and kNN source |
| `budgets` / `goals` | user_id, category/target, amount, period |
| `documents` / `chunks` | user_id (nullable for KB), doc_type, date range, text, `tsvector`, `vector(768)`, HNSW index |
| `memories` | user_id, kind, content, embedding, source_thread, created_at, deleted_at |
| `action_proposals` | user_id, thread_id, tool, args JSON, status (`pending/approved/rejected/executed`) — audit trail for HITL |
| `llm_calls` | user_id, thread_id, agent, model, tokens in/out, cost, latency, cache_hit |
| LangGraph checkpoint tables | managed by `langgraph-checkpoint-postgres` |

Text-to-SQL never touches base tables. It queries `analytics.v_transactions`, `analytics.v_budgets` and similar views. The views use `security_barrier`, inherit RLS through `security_invoker`, and are granted to the `finpilot_readonly` role only.

Money is `Decimal` end-to-end (Pydantic `condecimal`, never float). Multi-currency is stored. Aggregations convert to base currency from an FX table, which is a no-op for INR-only users.

---

## 5. Agent graph

```mermaid
flowchart TD
    START([user message]) --> IG[input_guard<br/>injection · PII · scope]
    IG -->|blocked| REFUSE[refusal / safe reply]
    IG --> MEM[load_memory + summarize_if_long]
    MEM --> SUP{supervisor<br/>Intent model - small LLM}
    SUP -->|simple| ROUTE{{route}}
    SUP -->|multi_step| PLAN[planner: emit Plan steps]
    PLAN --> EXEC[executor: dispatch step to specialist]
    EXEC -->|next step| EXEC
    EXEC --> CRITIC
    ROUTE --> AN[analyst]
    ROUTE --> CAT[categorizer]
    ROUTE --> DOC[document]
    ROUTE --> INS[insights]
    ROUTE --> PLN[budget/goal planner]
    ROUTE --> KB[knowledge - RAG]
    AN & CAT & DOC & INS & PLN & KB --> CRITIC[critic / reflection<br/>+ numeric grounding]
    CRITIC -->|fails, retries left| SUP
    CRITIC -->|write proposed| HITL[[interrupt: confirm action]]
    HITL -->|approve| APPLY[execute write tool]
    HITL -->|reject| RESP
    APPLY --> RESP
    CRITIC -->|ok| OG[output_guard<br/>schema · advice refusal · toxicity]
    RESP --> OG
    OG --> END([stream answer + citations + UI payloads])
    REFUSE --> END
```

- **State** (`FinPilotState`, a TypedDict with Pydantic sub-models): messages, intent, plan, step results, tool results ledger (the grounding source), citations, pending proposal, budget counters (steps, tool calls, tokens, cost).
- **Specialists** are ReAct-style subgraphs. Each has its own tool subset and prompt. Independent tool calls in one model turn run concurrently with `asyncio.gather`.
- **Limits:** `max_steps`, `max_tool_calls`, `max_tokens` and `max_cost_usd` per request are checked in a wrapper around every node. If a limit is hit, the graph returns a graceful "I couldn't finish this within limits" with whatever partial, grounded results it has.
- **Tool errors** return to the model as `ToolError{code, message, hint}`. A failing tool gets one corrected retry, then the agent gives up on it.
- **HITL:** write tools (`create_budget`, `recategorize`, `add_transaction`, `set_goal`) never execute directly. They create an `action_proposal` and call `interrupt()`. The UI resumes via `POST /threads/{id}/resume {decision}`.
- **Persistence:** `AsyncPostgresSaver` per `thread_id`. `GET /admin/threads/{id}/history` lists checkpoints, and replay forks from a checkpoint id (time-travel).

---

## 6. LLM gateway & cost

- `config/models.yaml` maps **task → ordered model chain** (router, analysis, extraction_vision, critic, embeddings, judge). LiteLLM `Router` provides fallbacks, retries with exponential backoff, and timeouts.
- Every call passes through `LLMGateway.complete(task, messages, schema=...)`. The gateway does PII redaction, structured output via JSON schema (with a validation-repair retry), records cost, tokens and latency to `llm_calls` and Prometheus, and emits trace spans.
- **Semantic cache:** key = (user_id, task, data_version, embedding of normalized question), similarity ≥ 0.95. `data_version` is a per-user counter bumped on any write, so a data change invalidates the cache without a scan. Only final answers from read-only turns are cached.

---

## 7. Safe Text-to-SQL

1. Build the schema context from the database itself (view and column `COMMENT`s written by migration 0002, so it cannot drift), and retrieve the most similar worked examples from `app/sql/examples.yaml` by embedding similarity (in memory, since the corpus is about a dozen items), falling back to keyword overlap if embeddings are down.
2. The LLM generates SQL.
3. `sqlglot` validation: single statement, `SELECT`/CTE only, every referenced table ∈ whitelist, no functions on a denylist (`pg_sleep`, `dblink`, `lo_*`, `set_config`, …), `LIMIT ≤ 500` injected or clamped.
4. Execute on a separate connection pool as `finpilot_readonly`, inside a read-only transaction that sets `app.user_id` (transaction-local) and `statement_timeout = 3s`. `CURRENT_DATE`/`now()` are rewritten to literals from the app clock, so pinned-date evals are deterministic.
5. On a DB error, feed the error back to the model and retry, at most 2 times.

The SQL validator is pure and fully unit-tested with an adversarial corpus.

---

## 8. RAG

- **Ingestion** (ARQ job): parse (PDF via `pypdf`/`pdfplumber`, images via vision model, CSV via mappers) → semantic chunking (sentence embeddings, breakpoint on similarity drop, bounded token size) → metadata → embeddings → `chunks`.
- **Retrieval:** a multi-query rewrite produces 3 variants. For each variant, run pgvector cosine top-k (HNSW) and Postgres `ts_rank_cd` FTS top-k, both with metadata filters (user_id via RLS, doc_type, date range). Results are fused with Reciprocal Rank Fusion (k=60), then a cross-encoder rerank (`BAAI/bge-reranker-v2-m3` locally, Cohere optional) keeps the top-n.
- **Knowledge base:** curated markdown (budgeting methods, 50/30/20, emergency funds, Indian tax basics 80C/80D/HRA, glossary) with a source URL per document. It has `user_id = NULL` and an RLS policy that allows reading shared rows.
- **Uploaded documents are untrusted:** chunks pass the injection detector at ingestion and are wrapped in data delimiters in prompts.

---

## 9. ML modules (`app/ml`)

| Problem | Method | Why not LLM |
|---------|--------|-------------|
| Categorization | rules (merchant regex, MCC-like keywords) → kNN over the user's labelled transaction embeddings (k=5, distance-weighted vote, confidence = vote share) → LLM with few-shot from the user's corrections if confidence < τ | cheap, fast, learns per-user instantly |
| Recurring / subscriptions | group by normalized merchant, detect regular intervals (median gap ∈ {7, 14, 30, 365} ± tolerance, low CV) and amount clusters; flag price hikes | deterministic, explainable |
| Anomalies | robust z-score (median/MAD) per category & merchant; IsolationForest over (amount, day-of-month, merchant frequency); exact/near duplicate detection within 3 days | needs statistics, not language |
| Forecast | `statsmodels` ExponentialSmoothing on daily cumulative spend + remaining-days projection with prediction interval; falls back to run-rate for short histories | explainable, cheap |

---

## 10. Guardrails

Code lives in `app/guardrails/`. The `GuardrailPipeline` combines an always-on local layer with
an optional provider; [ADR-0008](adr/0008-guardrails.md) covers the decision and the measured
results.

- **PII (`pii.py`):** Presidio plus Indian recognizers (PAN, Aadhaar, IFSC, UPI ID, Indian
  phone numbers, context-gated bank account numbers).
  - Sensitive identifiers (Aadhaar, PAN, card, bank account, passport) are masked before any
    model call that leaves the machine, before memories are stored, and before embeddings.
  - PERSON spans are kept only in a name-like shape, so merchants aren't masked.
- **Input, in two phases inside the graph:**
  - `input_guard` runs a fast local screen: injection heuristics over normalised text
    (zero-width characters, spaced-out letters, base64) and advice rules.
  - The LLM safety classifier (`guardrails/classify.v2`, qwen2.5 7B locally) runs concurrently
    with routing in the supervisor, so it adds no sequential latency to allowed requests.
  - A block ends the turn with a policy message; no tool runs.
- **Documents:** uploaded text is scanned for instructions addressed to an AI reader. Flagged
  documents are stored but excluded from retrieval.
- **Output:** personalised buy/sell advice and toxicity are blocked. Numeric grounding
  (§5, ADR-0005) is a separate gate.
- **Providers:** `local` (default). `nemo` adds NeMo Guardrails self-check rails through the
  same LLM gateway. `bedrock` adds `ApplyGuardrail`. Local PII masking and heuristics always run
  first.

---

## 11. Memory

- **Short-term:** messages live in the LangGraph checkpointer (Postgres). When a thread passes
  `summarize_after_chars`, older turns are folded into `summary` (`memory/summarize`) and only
  recent turns are sent to the model.
- **Long-term (`app/memory/`):**
  - **Extraction:** a turn that finished (and wasn't served from cache) schedules an ARQ job
    `extract_memories`, deferred by `memory_idle_seconds`. There is one job id per thread, so a
    burst of turns runs a single extraction. The job reads the thread from the checkpointer,
    extracts typed candidates (preference, goal, fact, correction) with structured output,
    masks sensitive PII, and dedups by embedding distance (≤ 0.12) or exact text, keeping at
    most 200 memories per user.
  - **Recall:** specialists get the top-k memories by cosine distance (≤ 0.6), falling back to
    the most recent ones.
  - **User control:** the `/memories` page and API let users list, add and forget memories, or
    forget everything. Forgetting wipes content and embedding immediately; a daily cron purges
    the rows after `memory_retention_days`. All of it runs under RLS.

---

## 12. Streaming protocol (SSE)

`POST /chat/{thread_id}/stream` emits typed events:

```
event: node_start      data: {"node":"analyst","ts":...}
event: tool_call       data: {"id":"tc_1","tool":"compare_periods","args":{...}}
event: tool_result     data: {"id":"tc_1","ok":true,"ui":{"type":"bar_chart",...}}
event: token           data: {"text":"..."}
event: citation        data: {"id":"txn:…|chunk:…","label":"..."}
event: interrupt       data: {"proposal_id":"...","tool":"create_budget","args":{...},"summary":"..."}
event: done            data: {"usage":{"tokens":..,"cost_usd":..},"grounded":true}
event: error           data: {"code":"budget_exceeded","message":"..."}
```

Tool outputs carry an optional `ui` payload (`bar_chart`, `line_chart`, `table`, `stat`, `proposal_card`) that the frontend renders as components (generative UI).

---

## 13. Observability

[ADR-0010](adr/0010-observability.md) records the decision.

- `structlog` JSON logs with request_id, user and thread ids, and a secrets filter.
- OpenTelemetry tracing (`app/observability/tracing.py`), off unless an OTLP endpoint or
  Langfuse keys are configured:
  - automatic spans for FastAPI and httpx;
  - `agent.<node>`, `tool <name>` and `chat <model>` spans, the last with GenAI semantic
    attributes for tokens and model.
  - Spans carry metadata only, never prompt or answer text.
- Prometheus `/metrics` (bearer-protected when `METRICS_TOKEN` is set): request latency, LLM
  tokens, cost, cache hits, guardrail blocks and tool errors.
- `llm_calls` is the cost ledger:
  - `GET /admin/usage` and the admin **Usage** page (`/admin`) show calls, error rate, cache-hit
    rate, tokens, cost and p50/p95 latency by day, task, model and agent.
  - Admin cross-user reads go through a dedicated RLS policy.

---

## 14. Evaluation

[ADR-0011](adr/0011-evaluation-strategy.md) records the strategy; [docs/EVALS.md](EVALS.md) has
the latest results.

- Ground truth comes from SQL over the seeded data, not hand-written numbers.
- **Suites:**
  - Q&A: end to end through the graph.
  - Routing.
  - Categorization: rules, then kNN, then the LLM.
  - Receipts: synthetic rendered images.
  - RAG: retrieval ablation plus a faithfulness judge.
  - Guardrails: a dev set, plus a clean holdout set kept for reporting.
  - promptcheck: prompt v1 vs v2 suites generated from the real templates.
- **CI (`evals` job):** replays recorded model traffic (`llm-replay`, `evals/cassettes/`) for
  routing, guardrails, receipts and RAG retrieval, so the run is deterministic and needs no
  models or keys.
  - `evals/ci.py` gates every metric against `evals/thresholds.yaml` (floors, or `max:`
    ceilings) and against `evals/baselines/` (`max_drop`).
  - A prompt or request change that isn't re-recorded fails the job loudly.
  - Q&A and categorization put database ids into prompts, so they run live (`make eval`), and
    CI gates their committed results.
- `make eval-record` refreshes cassettes and baselines against local Ollama.

---

## 15. Deployment

[docs/DEPLOY.md](DEPLOY.md) is the guide and [ADR-0015](adr/0015-deployment.md) the decision.

- **Local:** `docker compose up` plus host Ollama.
- **GCP (Terraform in `infra/terraform`):**
  - Artifact Registry.
  - Cloud Run services `api`, `worker` (ARQ plus a health port, min 1, CPU always allocated)
    and `web`, plus a `migrate` job.
  - Cloud SQL Postgres 16 with pgvector, private IP and TLS.
  - Memorystore Redis with AUTH.
  - Secret Manager, with per-workload access.
  - Direct VPC egress.
  - WIF for keyless GitHub deploys.
  - `vertex` model profile, so there are no API keys.
- **AWS (documented):** ECS Fargate, RDS and ElastiCache, with Bedrock models and Bedrock
  Guardrails.
- **MCP:** `finpilot-mcp` runs over stdio for Claude Desktop or over streamable HTTP for remote
  clients. See [docs/MCP.md](MCP.md).

---

## 16. Phase plan

Follows Section 6 of the brief. Each phase ends with `make check` green and docs updated. (Per the project owner, nothing is committed per phase; all work is committed together at the end.)

| # | Phase | Exit criterion |
|---|-------|----------------|
| 1 | Foundation | `docker compose up` healthy; auth + CRUD tests green; CI runs |
| 2 | Data & ML | categorization accuracy on eval set reported; ML unit tests |
| 3 | Gateway, tools, Text-to-SQL | SQL validator rejects 100% of adversarial cases |
| 4 | Agent graph | Q&A eval ≥ threshold; HITL e2e |
| 5 | RAG & documents | RAGAS faithfulness/context ≥ thresholds |
| 6 | Memory & guardrails | injection + PII suites pass; memory CRUD |
| 7 | Frontend | Playwright e2e green |
| 8 | Observability & evals | CI blocks on eval regression |
| 9 | MCP & deploy | MCP works in Claude Desktop; deploy guide |
