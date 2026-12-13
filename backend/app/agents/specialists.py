"""Specialist agents: a prompt plus a focused tool subset each (brief §3.1)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Specialist:
    name: str
    prompt_key: str
    tools: tuple[str, ...]
    task: str = "analysis"
    #: tool run on the instruction before the model's first step (retrieval-first RAG): small
    #: models otherwise answer from memory and invent citations instead of searching.
    prefetch: str | None = None


SPECIALISTS: dict[str, Specialist] = {
    "analyst": Specialist(
        "analyst",
        "analyst/system",
        (
            "get_spending_summary",
            "compare_periods",
            "explain_month",
            "list_transactions",
            "list_categories",
            "run_safe_sql",
            "forecast_month_end",  # overlap: a misrouted forecast question still gets answered
        ),
    ),
    "insights": Specialist(
        "insights",
        "insights/system",
        (
            "find_subscriptions",
            "detect_anomalies",
            "forecast_month_end",
            "list_transactions",
            "upcoming_payments",
        ),
    ),
    "planner": Specialist(
        "planner",
        "planner/system",
        (
            "budget_status",
            "get_spending_summary",
            "forecast_month_end",
            "list_categories",
            "create_budget",
            "set_goal",
            "goal_plan_status",
            "required_sip",
            "retirement_status",
            "insurance_check",
            "emergency_fund",
        ),
    ),
    "simulator": Specialist(
        "simulator",
        "simulator/system",
        (
            "simulate_prepay_vs_invest",
            "project_sip",
            "monthly_cash_flow",
            "find_subscriptions",
            "required_sip",
        ),
    ),
    "portfolio": Specialist(
        "portfolio",
        "portfolio/system",
        (
            "portfolio_summary",
            "list_holdings",
            "holding_details",
            "list_sips",
            "capital_gains",
            "tax_harvest",
            "project_sip",
            "net_worth_status",
            "add_net_worth_item",
            "portfolio_health",
            "family_overview",
        ),
    ),
    "tax": Specialist(
        "tax",
        "tax/system",
        (
            "tax_saver_status",
            "compare_regimes",
            "set_tax_salary",
            "add_tax_deduction",
            "capital_gains",
        ),
    ),
    "categorizer": Specialist(
        "categorizer",
        "categorizer/agent",
        ("list_transactions", "list_categories", "recategorize", "add_transaction"),
    ),
    "knowledge": Specialist(
        "knowledge",
        "knowledge/system",
        ("search_knowledge", "get_spending_summary"),
        prefetch="search_knowledge",
    ),
    "document": Specialist(
        "document",
        "document/system",
        (
            "read_receipt",
            "list_documents",
            "search_knowledge",
            "add_transaction",
            "list_categories",
        ),
    ),
}


def register_specialist(specialist: Specialist) -> None:
    """Later phases (RAG, documents) add specialists without editing the graph."""
    SPECIALISTS[specialist.name] = specialist
