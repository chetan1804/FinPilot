# ADR-0002: LiteLLM gateway, task-based model routing, and host Ollama on macOS

- Status: Proposed
- Date: 2026-12-10

## Context
The brief requires OpenAI, Anthropic, Bedrock, Gemini/Vertex, Groq and Ollama, with model choice per task in config. The default must run free and locally. On macOS, Docker containers have no Metal GPU access, so Ollama inside Docker runs CPU-only and is too slow for an agent loop.

## Decision
- All LLM/embedding calls go through `app.llm.LLMGateway`, which wraps the LiteLLM `Router`.
- `config/models.yaml` maps each **task** (`router`, `analysis`, `critic`, `extraction_vision`, `memory_extraction`, `judge`, `embeddings`, `rerank`) to an ordered fallback chain, with per-task timeout, retries and max tokens. Profiles: `local` (default), `openai`, `anthropic`, `bedrock`, `gemini`, `groq`.
- Proposed local defaults for a 16 GB Apple-silicon machine: router `ollama/llama3.2:3b`; analysis/critic `ollama/qwen2.5:7b-instruct` (strong local tool calling); vision `ollama/qwen2.5vl:7b`; embeddings `ollama/nomic-embed-text` (768-d).
- Compose connects to Ollama at `http://host.docker.internal:11434`. An optional `ollama-docker` profile exists for Linux/NVIDIA hosts.
- Embedding dimension is fixed per deployment (768). Changing the embedding model requires a re-embed migration job.

## Router evaluation (2026-12-10)
`evals/routing/run.py` on `evals/datasets/routing.v1.jsonl` (40 labelled questions, 8 routes), local Ollama on Apple silicon:

| Router model | Prompt | Route accuracy | Multi-step accuracy | p50 latency |
|---|---|---|---|---|
| llama3.2:3b | route.v1 | 0.750 | 0.975 | 1.81 s |
| llama3.2:3b | route.v2 | **0.925** | 0.950 | **1.69 s** |
| qwen2.5:7b-instruct | route.v1 | 0.950 | 0.975 | 3.79 s |
| qwen2.5:7b-instruct | route.v2 | 0.950 | 0.975 | 4.60 s |

Decision: keep **llama3.2:3b + route.v2** as the local router. The prompt (decision rules + few-shot)
closed most of the gap; the remaining 2.5 points do not justify ~2.9 s extra on every turn. Remaining
misroutes go to a specialist that can still answer (overlapping tools: the analyst can also forecast,
the document specialist can also add transactions). Raw results: `evals/results/routing-20261210T*.json`.

## Consequences
+ Swapping providers is a config change, and evals can run the same suite across profiles.
+ Usable speed locally on a Mac.
− "docker compose up" alone isn't fully self-contained on macOS; the README documents `ollama pull` for the 4 models (~11 GB).

## Alternatives considered
- Provider SDKs directly: more code, and no unified cost tracking or fallbacks.
- LangChain chat models as gateway: weaker cost tracking and fallback semantics than LiteLLM.
