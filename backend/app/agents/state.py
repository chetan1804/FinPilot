"""Graph state. Everything stored here is plain JSON (dicts/lists/str) so checkpoints stay
portable; Pydantic models are used to build and validate the pieces."""

from __future__ import annotations

from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field

Route = Literal[
    "analyst",
    "insights",
    "planner",
    "simulator",
    "portfolio",
    "tax",
    "categorizer",
    "knowledge",
    "document",
    "smalltalk",
    "out_of_scope",
]


class Intent(BaseModel):
    route: Route = Field(description="Which specialist should handle the request.")
    multi_step: bool = Field(
        default=False,
        description="True only if the request needs several different specialists in sequence "
        "(e.g. compare spending, explain it, then propose a budget).",
    )
    standalone_question: str = Field(
        description="The user's request rewritten to be understandable without the chat history."
    )


class PlanStep(BaseModel):
    agent: Route
    instruction: str = Field(description="What this step must find out or do, in one sentence.")


class Plan(BaseModel):
    steps: list[PlanStep] = Field(min_length=1, max_length=4)


class StepResult(TypedDict):
    agent: str
    instruction: str
    answer: str


class LedgerEntry(TypedDict):
    """One tool call of this turn: the grounding and citation source."""

    id: str
    tool: str
    args: dict[str, Any]
    ok: bool
    output: dict[str, Any] | None
    error: dict[str, Any] | None
    agent: str


class Proposal(TypedDict, total=False):
    id: str | None
    tool: str
    args: dict[str, Any]
    summary: str
    details: dict[str, Any]
    status: str


class ChatMessage(TypedDict):
    role: Literal["user", "assistant"]
    content: str


class FinPilotState(TypedDict, total=False):
    # conversation (persists across turns)
    messages: list[ChatMessage]
    summary: str
    # current turn
    question: str
    standalone_question: str
    intent: dict[str, Any] | None
    plan: list[dict[str, Any]]
    step_index: int
    step_results: list[StepResult]
    ledger: list[LedgerEntry]
    draft: str
    answer: str
    grounding: dict[str, Any] | None
    critic_feedback: str | None
    critic_rounds: int
    proposal: Proposal | None
    blocked: dict[str, Any] | None
    halted: str | None
    memories: list[str]
    tool_calls: int
    steps: int
