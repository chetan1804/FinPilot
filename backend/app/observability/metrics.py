"""Prometheus metrics. Label sets are small and bounded (no user ids as labels)."""

from __future__ import annotations

from prometheus_client import Counter, Histogram

HTTP_REQUESTS = Counter(
    "finpilot_http_requests_total", "HTTP requests", ["method", "route", "status"]
)
HTTP_LATENCY = Histogram(
    "finpilot_http_request_seconds",
    "HTTP request latency",
    ["method", "route"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60),
)
LLM_TOKENS = Counter("finpilot_llm_tokens_total", "LLM tokens", ["task", "model", "kind"])
LLM_COST = Counter("finpilot_llm_cost_usd_total", "LLM cost in USD", ["task", "model"])
LLM_LATENCY = Histogram(
    "finpilot_llm_seconds",
    "LLM call latency",
    ["task", "model"],
    buckets=(0.1, 0.25, 0.5, 1, 2, 4, 8, 16, 32, 64),
)
LLM_ERRORS = Counter("finpilot_llm_errors_total", "LLM call failures", ["task", "model"])
CACHE_LOOKUPS = Counter("finpilot_semantic_cache_total", "Semantic cache lookups", ["result"])
TOOL_CALLS = Counter("finpilot_tool_calls_total", "Tool calls", ["tool", "outcome"])
TOOL_LATENCY = Histogram(
    "finpilot_tool_latency_seconds",
    "Tool latency",
    ["tool"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)
GUARDRAIL_BLOCKS = Counter("finpilot_guardrail_blocks_total", "Guardrail blocks", ["stage", "rule"])
AGENT_REQUESTS = Counter("finpilot_agent_requests_total", "Agent requests", ["route", "outcome"])
GROUNDED_ANSWERS = Counter("finpilot_grounded_answers_total", "Numeric grounding", ["grounded"])
CATEGORIZATION = Counter("finpilot_categorizations_total", "Transactions categorised", ["stage"])
