"""Per-request dependencies handed to graph nodes through LangGraph's runtime context."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.db.session import Database
from app.llm.budget import CallContext, RequestBudget
from app.llm.gateway import LLMGateway
from app.tools.base import ToolContext, ToolRegistry


@dataclass(frozen=True)
class AgentLimits:
    max_steps: int = 24  # node executions per turn
    max_tool_calls: int = 12
    max_react_iterations: int = 5
    max_plan_steps: int = 4
    max_critic_rounds: int = 1
    llm_critic: bool = True  # model-based review on multi-step answers
    history_turns: int = 6
    summarize_after_chars: int = 12_000


@dataclass
class GuardVerdict:
    allowed: bool
    reason: str | None = None
    rule: str | None = None
    message: str | None = None  # user-facing text when blocked
    text: str | None = None  # possibly redacted text to continue with


class Guard(Protocol):
    """``check_input`` is the fast screen (input_guard node); ``classify_input`` is the model
    phase, run concurrently with supervisor routing so its latency is mostly hidden."""

    async def check_input(self, text: str, deps: AgentDeps) -> GuardVerdict: ...
    async def classify_input(self, text: str, deps: AgentDeps) -> GuardVerdict: ...
    async def check_output(self, text: str, deps: AgentDeps) -> GuardVerdict: ...


class MemoryStore(Protocol):
    async def recall(self, user_id: uuid.UUID, query: str, k: int = 5) -> list[str]: ...


class AllowAll:
    """Default guard until a real provider is configured (app.guardrails)."""

    async def check_input(self, text: str, deps: AgentDeps) -> GuardVerdict:
        return GuardVerdict(True, text=text)

    async def classify_input(self, text: str, deps: AgentDeps) -> GuardVerdict:
        return GuardVerdict(True, text=text)

    async def check_output(self, text: str, deps: AgentDeps) -> GuardVerdict:
        return GuardVerdict(True, text=text)


@dataclass
class AgentDeps:
    user_id: uuid.UUID
    thread_id: str
    db: Database
    gateway: LLMGateway
    registry: ToolRegistry
    services: dict[str, Any] = field(default_factory=dict)
    guard: Guard = field(default_factory=AllowAll)
    memory: MemoryStore | None = None
    limits: AgentLimits = field(default_factory=AgentLimits)
    budget: RequestBudget = field(default_factory=RequestBudget)
    request_id: str | None = None
    currency: str = "INR"

    def call_ctx(self, agent: str) -> CallContext:
        return CallContext(self.user_id, self.thread_id, self.request_id, agent, self.budget)

    def tool_ctx(self, agent: str) -> ToolContext:
        return ToolContext(self.user_id, self.db, self.gateway, self.services, self.call_ctx(agent))
