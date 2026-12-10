"""Retrieval-first specialists: the prefetch tool runs before the model's first step."""

from __future__ import annotations

import uuid
from typing import Any, cast

from pydantic import BaseModel

from app.agents.deps import AgentDeps
from app.agents.react import run_specialist
from app.agents.specialists import SPECIALISTS, Specialist
from app.db.session import Database
from app.llm.gateway import LLMGateway
from app.tools import Tool, ToolContext, ToolRegistry
from app.tools.knowledge_tools import SearchArgs
from tests.agent.fakes import ScriptedGateway, text


class _Hits(BaseModel):
    query: str
    results: list[dict[str, str]]


def _registry(queries: list[str]) -> ToolRegistry:
    async def search(ctx: ToolContext, args: SearchArgs) -> _Hits:
        queries.append(args.query)
        return _Hits(query=args.query, results=[{"title": "Section 80C deductions",
                                                 "excerpt": "Limit: Rs 1,50,000."}])  # fmt: skip

    return ToolRegistry([Tool("search_knowledge", "search", SearchArgs, search)])


def _deps(gateway: ScriptedGateway, registry: ToolRegistry) -> AgentDeps:
    return AgentDeps(
        user_id=uuid.uuid4(),
        thread_id="t",
        db=cast(Database, None),
        gateway=cast(LLMGateway, gateway),
        registry=registry,
    )


async def _run(spec: Specialist, gw: ScriptedGateway, reg: ToolRegistry) -> Any:
    events: list[dict[str, Any]] = []
    outcome = await run_specialist(
        spec, "What is the 80C limit?", _deps(gw, reg), history=[], summary=None, memories=[],
        tool_calls_so_far=0, proposal=None, emit=events.append,
    )  # fmt: skip
    return outcome, events


async def test_knowledge_searches_before_the_model_answers() -> None:
    queries: list[str] = []
    gw = ScriptedGateway({"knowledge": [text("₹1,50,000 (Source: Section 80C deductions).")]})
    outcome, events = await _run(SPECIALISTS["knowledge"], gw, _registry(queries))
    assert queries == ["What is the 80C limit?"]
    assert [e["tool"] for e in outcome.ledger] == ["search_knowledge"]
    assert outcome.tool_calls == 1
    assert [e["event"] for e in events] == ["tool_call", "tool_result"]
    # the model's single call already sees the passages
    first_call = gw.calls[0][2]
    assert any(m.get("role") == "tool" and "1,50,000" in str(m.get("content")) for m in first_call)


async def test_specialists_without_prefetch_let_the_model_decide() -> None:
    queries: list[str] = []
    plain = Specialist("knowledge", "knowledge/system", ("search_knowledge",))
    gw = ScriptedGateway({"knowledge": [text("Hello.")]})
    outcome, _ = await _run(plain, gw, _registry(queries))
    assert queries == [] and outcome.ledger == []
