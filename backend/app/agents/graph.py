"""Assemble the NetFinMantra LangGraph (ARCHITECTURE §5)."""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agents import nodes
from app.agents.deps import AgentDeps
from app.agents.state import FinPilotState


def _after_guard(state: FinPilotState) -> str:
    return "finalize" if state.get("blocked") or state.get("halted") else "load_context"


def _after_supervisor(state: FinPilotState) -> str:
    if state.get("halted") or state.get("blocked"):
        return "finalize"
    route = str((state.get("intent") or {}).get("route", "analyst"))
    if route in ("smalltalk", "out_of_scope"):
        return route
    return "planner"


def _after_step(state: FinPilotState) -> str:
    if state.get("halted"):
        return "finalize"
    if state.get("step_index", 0) < len(state.get("plan", [])):
        return "execute_step"
    return "synthesize" if len(state.get("plan", [])) > 1 else "critic"


def _after_critic(state: FinPilotState) -> str:
    if state.get("halted"):
        return "finalize"
    return "rewrite" if state.get("critic_feedback") else "output_guard"


def _halt_or(next_node: str) -> Any:
    def route(state: FinPilotState) -> str:
        return "finalize" if state.get("halted") else next_node

    return route


def _after_finalize(state: FinPilotState) -> str:
    proposal = state.get("proposal")
    ok = not state.get("halted") and not state.get("blocked")
    return "propose" if ok and proposal and proposal.get("status") == "pending" else END


Graph = CompiledStateGraph[FinPilotState, AgentDeps, FinPilotState, FinPilotState]


def _add(
    g: StateGraph[FinPilotState, AgentDeps, FinPilotState, FinPilotState], name: str, fn: Any
) -> None:
    # nodes take (state, runtime); LangGraph's overloads cannot see through the node() wrapper
    g.add_node(name, fn)


def build_graph(checkpointer: BaseCheckpointSaver[Any] | None = None) -> Graph:
    g = StateGraph(FinPilotState, context_schema=AgentDeps)
    _add(g, "start_turn", nodes.start_turn)
    _add(g, "input_guard", nodes.input_guard)
    _add(g, "load_context", nodes.load_context)
    _add(g, "supervisor", nodes.supervisor)
    _add(g, "smalltalk", nodes.smalltalk)
    _add(g, "out_of_scope", nodes.out_of_scope)
    _add(g, "planner", nodes.planner)
    _add(g, "execute_step", nodes.execute_step)
    _add(g, "synthesize", nodes.synthesize)
    _add(g, "critic", nodes.critic)
    _add(g, "rewrite", nodes.rewrite)
    _add(g, "output_guard", nodes.output_guard)
    _add(g, "finalize", nodes.finalize)
    _add(g, "propose", nodes.propose)
    _add(g, "confirm", nodes.confirm)

    g.add_edge(START, "start_turn")
    g.add_edge("start_turn", "input_guard")
    g.add_conditional_edges("input_guard", _after_guard, ["finalize", "load_context"])
    g.add_conditional_edges("load_context", _halt_or("supervisor"), ["finalize", "supervisor"])
    g.add_conditional_edges(
        "supervisor", _after_supervisor, ["finalize", "smalltalk", "out_of_scope", "planner"]
    )
    g.add_edge("smalltalk", "output_guard")
    g.add_edge("out_of_scope", "finalize")
    g.add_conditional_edges("planner", _halt_or("execute_step"), ["finalize", "execute_step"])
    g.add_conditional_edges(
        "execute_step", _after_step, ["finalize", "execute_step", "synthesize", "critic"]
    )
    g.add_conditional_edges("synthesize", _halt_or("critic"), ["finalize", "critic"])
    g.add_conditional_edges("critic", _after_critic, ["finalize", "rewrite", "output_guard"])
    g.add_conditional_edges("rewrite", _halt_or("critic"), ["finalize", "critic"])
    g.add_edge("output_guard", "finalize")
    g.add_conditional_edges("finalize", _after_finalize, ["propose", END])
    g.add_edge("propose", "confirm")
    g.add_edge("confirm", END)
    return g.compile(checkpointer=checkpointer)
