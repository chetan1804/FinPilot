<p><img src="web/public/brand/mark.svg" alt="" width="56" height="56"></p>

# NetFinMantra

**Know your money. Grow your net worth.**

An agentic personal-finance assistant for Indian bank data. You ask "why was October so
expensive?" or "was I charged twice for anything?", and NetFinMantra answers from your own
transactions. Every number in an answer is computed by a deterministic tool and cited. Every
change (a budget, a goal, a recategorisation) waits for your confirmation.

It runs fully local on [Ollama](https://ollama.com) with no API keys. The same code runs on
Anthropic, OpenAI, Bedrock, Gemini/Vertex or Groq by changing one setting.

> **Demo GIF:** record one with `make up`, log in as `asha@finpilot.dev` / `finpilot-demo-1`,
> ask a spending question, approve a budget proposal and upload a receipt. Save it as
> `docs/demo.gif` and link it here. A screen recorder such as Kap at 1280×800 and under 15 s
> keeps it small.

## What it does

- **Chat over your money.** A LangGraph supervisor routes each request to a specialist:
  analyst, insights, planner, simulator, portfolio, tax, categorizer, knowledge or document.
  - Answers stream over SSE with a live steps panel and charts generated from tool results.
  - A numeric-grounding check rejects any number that no tool produced.
- **Mutual fund portfolio.** Import a CAMS/KFintech CAS PDF (password-protected) or a CSV.
  - See value, invested amount, gain, XIRR, 1-day change, allocation by asset class and fund
    house, and the SIPs detected from your transactions.
  - Cost basis is FIFO and XIRR is computed in code; NAVs refresh daily from AMFI.
  - Ask in chat: "how are my funds doing?", "which of my funds returned the most?"
- **Capital gains and tax harvesting.** Realised gains per financial year from your fund sales.
  - Short and long term by fund type under the post-Budget-2024 rules, with set-off of losses,
    the ₹1.25 lakh equity LTCG exemption and an estimated tax at your slab.
  - How much long-term gain you can still book tax-free this year, which units would book it,
    and when more units turn long term. ELSS units in their 3-year lock-in are left out.
  - Ask in chat: "what are my capital gains this year?", "how much LTCG can I harvest?"
  - For your ITR: Schedule 112A lines per fund, gains by Schedule CG period, and a CSV
    download. Equity bought before 1 Feb 2018 uses the grandfathered cost when the 31 Jan
    2018 NAV is on record.
- **Retirement planner.** How big a corpus you need to retire, and whether you are on track.
  - Living costs come from your spending (without EMIs) and grow with inflation.
  - Counts EPF, PPF and NPS from net worth, plus the funds and SIPs you set aside.
  - Shows the monthly SIP needed and how long the money lasts.
  - Try retiring 5 years earlier or later.
  - Ask in chat: "can I retire at 55?"
- **Insurance check.** Whether your life and health cover is enough.
  - Life cover needed = years of income + loans − savings. Health cover is checked against a
    target you set.
  - Flags health cover that comes only through your job.
  - Finds insurance premiums in your bank that you haven't added yet.
  - Premiums with a due date show up in upcoming payments.
  - Facts about cover only, never products. Ask in chat: "is my term cover enough?"
- **Emergency fund.** How many months of spending and loan EMIs your reachable money covers.
  - Counts bank balances, liquid and short-term debt funds, and FDs; leaves out equity, gold,
    PPF, EPF, NPS and funds linked to a goal.
  - Target of 6 months, or 9 when someone relies on your income; pick 3 to 12 on the page.
  - Ask in chat: "how many months would my emergency fund last?"
- **Family view.** Your money and that of family members who share theirs with you, added up.
  - Share a read-only summary with another NetFinMantra user by email; either of you can stop it.
  - They see totals only (net worth, funds, loans, emergency months), never transactions,
    holdings or chats.
  - Ask in chat: "what is our family's combined net worth?"
- **Upcoming payments.** Everything due in the next 7 to 90 days, by date.
  - SIPs per fund, loan EMIs, rent and bills, subscriptions, and income tax dates.
  - Totals for the next 7 days and the whole window, by type and by week.
  - Checks the bank balance left after the payments, and warns when it runs low.
  - Payments expected since your last import are shown as "not imported yet", not missed.
  - Ask in chat: "what's due this week?"
- **Goal planner.** For each savings goal: the monthly SIP it needs, and whether you are on
  track.
  - The target grows with inflation, and the SIP can step up every year.
  - Counts the funds and running SIPs you set aside for the goal.
  - Includes a "how much SIP do I need?" calculator.
  - Ask in chat: "am I on track for my goals?", "SIP for 1 crore in 20 years?"
- **Portfolio health check.** What your funds cost in expense ratios, and what a regular plan
  costs against the same fund's direct plan, over a year and over 10 years.
  - Also shows overlap between funds, the biggest stocks across all funds, and several funds in
    one category.
  - These are facts, not advice. Expense ratios and holdings load from CSV with
    `python -m app.scripts.load_fund_data`.
  - Ask in chat: "do my funds overlap?", "how much am I paying in expense ratios?"
- **Net worth.** Mutual funds update from your portfolio. Add the rest once: bank balance
  (it follows the account's transactions), FD, PPF, EPF, NPS, gold, property, and loans.
  - NetFinMantra keeps each one current: interest on deposits, and one EMI a month off each loan.
  - See the total, the 12-month change, monthly snapshots, the split by asset class and EMIs left.
  - Ask in chat: "what's my net worth?", "how much do I still owe on my car loan?"
- **Tax saver.** 80C, 80D, NPS and 80TTA found in your own bank and fund transactions.
  - See how much of each limit is used and left before 31 March. Add what NetFinMantra can't see
    (EPF, home loan), and rule out a wrong match.
  - Old vs new regime on your salary, with the break-even deductions; the rules are in code.
  - Ask in chat: "how much of my 80C is left?", "old or new regime for me?"
- **What-if simulator.** "Prepay 2 lakh on my home loan or invest it?" and SIP projections.
  - Deterministic maths, with assumptions you can change in the UI.
  - The answer shows both outcomes and the breakeven return, never a recommendation.
- **Changes need confirmation.** Write tools only *propose*. The graph pauses on a LangGraph
  interrupt and the UI shows a confirmation card. Proposals survive reloads and expire.
- **Safe Text-to-SQL.** For questions the typed tools can't answer:
  - SQL is parsed and validated (single SELECT, allow-listed views and functions, row limit,
    timeout).
  - It runs as a read-only role under Postgres row-level security, so it can only ever see the
    caller's rows.
- **Classic ML where it beats an LLM.**
  - Categorization: rules first, then kNN over embeddings, then the LLM.
  - Subscription and price-change detection.
  - Anomalies: robust z-scores, IsolationForest and duplicate detection.
  - Month-end forecast with a range.
- **RAG with citations.** Hybrid search (pgvector plus Postgres full-text, fused with RRF),
  cross-encoder reranking, and a curated knowledge base on Indian personal finance (80C, 80D,
  HRA, NPS, tax regimes, UPI safety), plus your own uploaded statements.
- **Receipts.** A vision model extracts merchant, date, total, tax and line items. Calibrated
  per-field confidence flags uncertain fields for review before anything is saved.
- **Memory.** Long-term memories (preferences, goals, corrections) are extracted in the
  background after a conversation goes quiet. You can view and delete them.
- **Guardrails.**
  - Presidio PII masking with Indian identifiers (PAN, Aadhaar, UPI, IFSC).
  - Prompt-injection and document-injection defence.
  - Refusal of personalised investment advice, output checks.
  - Optional NeMo Guardrails or Bedrock Guardrails providers.
- **MCP server.** `finpilot-mcp` exposes the tools to Claude Desktop and other agents, with the
  same auth, scopes and RLS ([docs/MCP.md](docs/MCP.md)).
- **Observability.** OpenTelemetry traces (HTTP, agent nodes, tools, LLM calls), Prometheus
  metrics, structured logs, and an admin usage page for calls, tokens, cost, cache hits, errors
  and latency.

## Architecture

```mermaid
flowchart LR
    U[Browser] -->|HTTPS| WEB[Next.js BFF<br/>httpOnly session]
    WEB -->|REST + SSE| API[FastAPI]
    CD[Claude Desktop / agents] -->|MCP + token| MCP[finpilot-mcp]
    API --> AG[LangGraph<br/>supervisor → specialists → critic]
    MCP --> TOOLS
    AG --> TOOLS[Typed tools]
    TOOLS --> SVC[Services] --> PG[(Postgres 16 + pgvector<br/>row-level security)]
    AG --> GW[LLM gateway · LiteLLM<br/>routing · fallback · cost · semantic cache]
    GW --> OL[Ollama]
    GW --> CLOUD[Anthropic · OpenAI · Bedrock · Vertex · Groq]
    AG --> GR[Guardrails<br/>Presidio · heuristics · classifier]
    API --> RD[(Redis<br/>cache · rate limits · ARQ)]
    WK[ARQ worker<br/>memory · embeddings · purge] --> RD
```

The full design is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): the agent graph, the SSE
protocol, the data model, Text-to-SQL, RAG, memory, guardrails, observability, evaluation and
deployment.

**Stack:**
- Backend: Python 3.12, FastAPI, Pydantic v2, LangGraph, LiteLLM, SQLAlchemy 2 (async),
  Alembic, Postgres 16 with pgvector, Redis, ARQ, scikit-learn, Presidio, fastembed.
- Frontend: Next.js 16 (App Router), TypeScript, Tailwind.
- Tooling: uv, ruff, mypy --strict, pytest, Playwright, Terraform.

## Quick start (local, no API keys)

You need Docker, [uv](https://docs.astral.sh/uv/), Node 22 and Ollama.

```bash
make models          # pulls llama3.2:3b, qwen2.5:7b-instruct, qwen2.5vl:7b, nomic-embed-text (~11 GB)
cp .env.example .env # every value has a working local default
make up              # postgres :5434, redis :6380, api :8001, worker, web :3000
make seed            # two demo users with 12 months of synthetic transactions
```

Open <http://localhost:3000> and log in as `asha@finpilot.dev` / `finpilot-demo-1`, an admin
who also sees the **Usage** page, or as `rohan@finpilot.dev` with the same password. API docs
are at <http://localhost:8001/docs>.

To develop without containers for the app itself:

```bash
make install && make migrate && make seed
cd backend && uv run uvicorn app.main:create_app --factory --reload --port 8001
cd web && FINPILOT_API_URL=http://localhost:8001 npm run dev
```

**Cloud models:** set `MODEL_PROFILE` (`openai-mini`, `openai`, `claude`, `anthropic`,
`bedrock`, `gemini`, `vertex` or `groq`) and the provider's key in `.env`. `openai-mini` and
`claude` are the low-cost profiles. Model per task is configuration
(`config/models.yaml`), not code.

**Deploy:** [docs/DEPLOY-VM.md](docs/DEPLOY-VM.md) runs the whole stack on one small server
with OpenAI's small models for about $7–10 a month, the cheapest way to host a demo.
[docs/DEPLOY.md](docs/DEPLOY.md) covers GCP (Terraform: Cloud Run, Cloud SQL,
Memorystore, Secret Manager, keyless CI deploys) and the AWS alternative (ECS Fargate, RDS,
ElastiCache, Bedrock and Bedrock Guardrails).

## Results

<!-- EVAL TABLE -->

## Development

| Command | What it runs |
|---|---|
| `make check` | ruff, mypy --strict, import-layer contracts, promptcheck suite validation, pytest with coverage (testcontainers Postgres and Redis) |
| `make web-check` | ESLint, tsc, Next.js production build |
| `make e2e` | Playwright UI tests against a mocked backend |
| `make eval` | every eval suite live against local models, then the gate |
| `make eval-gate` | what CI runs: replay recorded model traffic and gate against thresholds and baselines |
| `make eval-record` | re-record cassettes and baselines after a prompt or model change |
| `make promptcheck` | prompt v1 vs v2 suites (router, safety classifier) on local Ollama |

CI (`.github/workflows/ci.yml`) runs:
- backend lint, types and tests (coverage ≥ 85%);
- prompt-suite freshness;
- web lint, build and Playwright;
- the replayed eval gate;
- a dependency audit and secret scan;
- an image build.

## Design decisions

Each significant choice has an ADR in [docs/adr](docs/adr):

| ADR | Decision |
|---|---|
| [0001](docs/adr/0001-agent-orchestration-langgraph.md) | LangGraph supervisor with specialists, plan-and-execute and a critic |
| [0002](docs/adr/0002-litellm-gateway-and-model-routing.md) | LiteLLM gateway; model per task; router choice measured (llama3.2:3b with prompt v2) |
| [0003](docs/adr/0003-postgres-single-datastore.md) | Postgres as the single datastore (OLTP, vectors, FTS, checkpoints) |
| [0004](docs/adr/0004-rls-and-safe-text-to-sql.md) | Row-level security everywhere; validated read-only Text-to-SQL |
| [0005](docs/adr/0005-numeric-grounding.md) | Numeric grounding: every number traceable to a tool result |
| [0006](docs/adr/0006-hybrid-retrieval.md) | Hybrid retrieval (vector, FTS, RRF, rerank) |
| [0007](docs/adr/0007-hybrid-categorization.md) | Categorization: rules, then kNN, then LLM |
| [0008](docs/adr/0008-guardrails.md) | Local guardrails first; NeMo and Bedrock optional; measured on a clean holdout |
| [0009](docs/adr/0009-background-jobs-arq.md) | ARQ background jobs |
| [0010](docs/adr/0010-observability.md) | OpenTelemetry over OTLP; `llm_calls` as the cost ledger |
| [0011](docs/adr/0011-evaluation-strategy.md) | SQL-computed ground truth; replayed evals as a CI gate |
| [0012](docs/adr/0012-auth-and-api.md) | JWT with refresh rotation and reuse detection; scoped personal tokens for MCP |
| [0013](docs/adr/0013-money-and-csv-import.md) | Decimal money; idempotent CSV import with bank mappers |
| [0014](docs/adr/0014-frontend.md) | Next.js BFF with httpOnly cookies; generative UI from tool payloads |
| [0015](docs/adr/0015-deployment.md) | Cloud Run, Cloud SQL and Terraform; AWS documented |
| [0016](docs/adr/0016-what-if-simulator.md) | What-if simulator: deterministic projections, the LLM only explains |
| [0017](docs/adr/0017-mutual-fund-portfolio.md) | Mutual fund portfolio: CAS import, AMFI NAVs, FIFO and XIRR in code |
| [0018](docs/adr/0018-capital-gains-tax-harvesting.md) | Capital gains and tax harvesting: Indian tax rules in tested code |
| [0019](docs/adr/0019-tax-saver.md) | Tax saver: deductions from your own records, old vs new regime in code |
| [0020](docs/adr/0020-net-worth.md) | Net worth: items valued forward from a date, snapshots for the trend |
| [0021](docs/adr/0021-portfolio-health.md) | Portfolio health check: costs, regular vs direct, overlap, concentration |
| [0022](docs/adr/0022-goal-planner.md) | Goal planner: required SIP from linked funds, with inflation and step-up |
| [0023](docs/adr/0023-retirement-planner.md) | Retirement planner: corpus from today's spending, counting EPF, PPF, NPS and funds |
| [0024](docs/adr/0024-upcoming-payments.md) | Upcoming payments: recurring debits, SIPs, loan EMIs and tax dates in one list |
| [0025](docs/adr/0025-insurance-check.md) | Insurance check: life cover from income, loans and savings, and health cover against a target |
| [0026](docs/adr/0026-itr-emergency-family.md) | Capital gains for the ITR, the emergency fund check, and the family view |
| [0027](docs/adr/0027-demo-production-hardening.md) | Hardening for a small demo on a public domain |
| [0028](docs/adr/0028-netfinmantra-brand.md) | Renaming to NetFinMantra: logo, favicon and one source for the name |
| [0029](docs/adr/0029-single-vm-small-models.md) | One small server and small OpenAI models for the tester demo |
| [0030](docs/adr/0030-public-signup-daily-ai-cap.md) | Public sign-up with a daily AI cost cap per account |

## Repository layout

```
backend/app/
  api/          routes (thin): auth, finance, insights, simulate, portfolio, chat SSE, documents,
                memories, admin
  agents/       LangGraph graph, supervisor, specialists, critic, grounding, runner
  tools/        typed tools (read, write-with-approval, Text-to-SQL, knowledge, simulation,
                portfolio)
  services/     business logic        repositories/  DB access
  llm/          LiteLLM gateway, budgets, semantic cache
  rag/          chunking, ingestion, hybrid retrieval, reranking, curated KB
  ml/           categorization, subscriptions, anomalies, forecast
  sim/          what-if projections (EMI, prepay vs invest, SIP), goal planning (required SIP)
                and retirement (corpus needed, how long it lasts)
  schedule/     upcoming payment dates from recurring series, and income tax dates
  insurance/    life cover need (income, loans, savings) and health cover against a target
  emergency/    reachable money by how fast it can be taken out, against months of spending
  portfolio/    fund maths (FIFO lots, XIRR, SIP detection, asset class), capital gains tax
                and the health check (overlap, look-through exposure, regular vs direct cost)
  taxes/        income tax (old and new regime, 87A, section caps) and deduction detection
  networth/     valuing assets and loans from a date to today (interest, EMIs, bank flows)
  ingest/       parsers: bank CSVs, CAS statements, AMFI NAV file, fund CSV
  guardrails/   PII, policies, local and NeMo and Bedrock providers, pipeline
  memory/       long-term memory store and extraction
  mcp/          finpilot-mcp server
  observability/ logging, metrics, tracing
  prompts/      versioned Jinja templates (<agent>/<name>.vN.j2)
web/            Next.js app (BFF route handlers, chat, dashboard, portfolio, tax, what-if, documents,
                memory, admin)
evals/          datasets, suite runners, cassettes, baselines, thresholds, promptcheck suites
infra/terraform GCP deployment
docs/           architecture, ADRs, evals, deploy, MCP
```

## Security notes

- Passwords are hashed with argon2. Access tokens are short-lived JWTs; refresh tokens rotate,
  and reuse revokes the whole token family.
- The browser never sees a token: the Next.js BFF keeps them in httpOnly cookies, allow-lists
  upstream paths and checks Origin on mutations.
- Postgres RLS on every user table, with `FORCE ROW LEVEL SECURITY`. Text-to-SQL runs as a
  separate read-only role.
- Sensitive identifiers are masked before any external model call. Traces carry metadata only.
- Rate limits are per user and per bucket. Secrets come from the environment or Secret Manager
  and are never logged.
- Synthetic data only: the seeded users and receipts are generated and labelled as such.
- In production (ADR-0027): sign-up is invite-only, the API refuses to start with unsafe
  settings, API docs are off, login and sign-up are rate-limited per email, and both the web
  app and the API send security headers (CSP, HSTS, frame denial). The published demo password
  works locally only.
