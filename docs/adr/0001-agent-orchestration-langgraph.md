# ADR-0001: Supervisor + specialist agents on LangGraph, with plan-and-execute only for multi-step intents

- Status: Accepted (implemented in `backend/app/agents/`)
- Date: 2026-12-10

## Context
Questions range from one-tool lookups ("what did I spend on Swiggy last month?") to multi-step requests ("compare, explain, then suggest a budget"). Running a planner on every request adds latency and cost and gives small local models more ways to fail.

## Decision
- A **supervisor** node classifies intent into a Pydantic `Intent {route, complexity, needs_write}` using the cheap `router` model.
- `complexity == simple` → route straight to one specialist subgraph (analyst, categorizer, document, insights, planner, knowledge).
- `complexity == multi_step` → **planner** emits a typed `Plan[Step]`; **executor** dispatches each step to a specialist and accumulates results.
- Every path ends at a **critic** node: an LLM rubric ("does the answer address the question using only these results?") plus the deterministic numeric-grounding check (ADR-0005). The critic can send the request back once.
- Write actions go through `interrupt()` (HITL). State is persisted with `AsyncPostgresSaver`.
- Global per-request limits (steps, tool calls, tokens, cost) are enforced by a node wrapper, not by prompts.

## Consequences
+ Simple questions take about 2 LLM calls (router + specialist), and multi-step stays possible.
+ Specialists have small tool sets, which matters a lot for tool-selection accuracy on small models.
− Two code paths (direct vs plan) to test. Mitigated by routing evals with tool-selection accuracy.

## Alternatives considered
- Single ReAct agent with all tools: simpler, but tool-selection accuracy drops as tools grow, especially on 3–8B local models.
- CrewAI/AutoGen: less control over state, interrupts and persistence than LangGraph.

## Implementation notes (Phase 4)
- `Intent` is `{route, multi_step, standalone_question}`. The rewritten standalone question feeds the planner and specialists. Write intent is not predicted: write tools are simply the only path to a change, and they always interrupt.
- Graph: `start_turn → input_guard → load_context → supervisor → planner → execute_step* → [synthesize] → critic ⇄ rewrite → output_guard → finalize → [propose → confirm(interrupt)]`. Single-step requests skip `synthesize`: the specialist's answer is the draft.
- The LLM critic rubric runs only on multi-step answers. On single-step answers the deterministic grounding check is the critic, which saves one 7B-model call per question on the local profile.
- Specialists are ReAct loops over a focused tool subset (≤ 6 tools). Independent tool calls in one model turn run with `asyncio.gather`. Tool errors return as `{error, message, hint}`, and a tool that fails twice is withdrawn for the rest of the turn. Tool calls printed as JSON text by small models are recovered.
- HITL: `propose` persists an `action_proposals` row *before* `confirm` calls `interrupt()`, because LangGraph re-runs the interrupted node from its start on resume. A new message on a thread with a pending confirmation marks it `rejected` ("superseded") and discards the paused run.
- Checkpoints live in a dedicated `langgraph` schema created by the admin role. The app role gets DML only. Ownership is enforced through the RLS-protected `threads` table before any checkpoint access. Admin time-travel lists any thread's checkpoints but replays only the admin's own threads, so it never impersonates another user.
- A per-thread Redis lock rejects concurrent turns on the same thread (HTTP 409).
- Semantic cache: only the first turn of a thread (so the question is standalone), and only grounded, unblocked, completed answers with no proposal. The key includes `data_version`.
