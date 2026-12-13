"""Generative-UI payloads and citations derived from tool outputs (ARCHITECTURE §12).

The frontend renders ``ui`` payloads as components: bar_chart, line_chart, table, stat,
what_if, portfolio, capital_gains, tax_harvest, tax_saver, net_worth, portfolio_health,
goal_plan, sip_calc, retirement, upcoming, insurance, emergency, family, proposal_card. Shapes are
deliberately small and chart-library agnostic.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

MAX_ROWS = 25


def _f(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _txn_rows(txns: list[dict[str, Any]]) -> list[list[Any]]:
    return [
        [
            t.get("posted_at"),
            t.get("merchant") or t.get("description"),
            t.get("category"),
            _f(t.get("amount")),
        ]
        for t in txns[:MAX_ROWS]
    ]


def ui_payload(tool: str, out: dict[str, Any]) -> dict[str, Any] | None:
    if tool == "get_spending_summary":
        groups = out.get("groups", [])
        if out.get("group_by") == "month":
            return {
                "type": "line_chart",
                "title": "Spending by month",
                "x": "month",
                "series": [
                    {"name": "spent", "points": [[g["key"], _f(g["total"])] for g in groups]}
                ],
            }
        return {
            "type": "bar_chart",
            "title": f"Spending by {out.get('group_by')}",
            "bars": [{"label": g["key"], "value": _f(g["total"])} for g in groups],
            "total": _f(out.get("total")),
        }
    if tool == "compare_periods":
        a, b = out.get("period_a", {}), out.get("period_b", {})
        return {
            "type": "bar_chart",
            "title": "Period comparison",
            "grouped": True,
            "series_names": [
                f"{a.get('start')}..{a.get('end')}",
                f"{b.get('start')}..{b.get('end')}",
            ],
            "bars": [
                {"label": g["key"], "values": [_f(g["total_a"]), _f(g["total_b"])]}
                for g in out.get("groups", [])
            ],
        }
    if tool == "explain_month":
        return {
            "type": "bar_chart",
            "title": f"What changed in {out.get('month', '')[:7]}",
            "bars": [
                {"label": g["key"], "value": _f(g["delta"])} for g in out.get("category_deltas", [])
            ],
        }
    if tool == "list_transactions":
        return {
            "type": "table",
            "title": "Transactions",
            "columns": ["date", "merchant", "category", "amount"],
            "rows": _txn_rows(out.get("transactions", [])),
        }
    if tool == "find_subscriptions":
        return {
            "type": "table",
            "title": "Subscriptions",
            "columns": ["merchant", "cadence", "amount", "monthly cost", "next due"],
            "rows": [
                [
                    s.get("merchant"),
                    s.get("cadence"),
                    _f(s.get("amount")),
                    _f(s.get("monthly_cost")),
                    s.get("next_expected"),
                ]
                for s in out.get("subscriptions", [])[:MAX_ROWS]
            ],
        }
    if tool == "detect_anomalies":
        return {
            "type": "table",
            "title": "Unusual transactions",
            "columns": ["date", "merchant", "kind", "amount", "reason"],
            "rows": [
                [
                    a.get("posted_at"),
                    a.get("merchant"),
                    a.get("kind"),
                    _f(a.get("amount")),
                    a.get("reason"),
                ]
                for a in out.get("anomalies", [])[:MAX_ROWS]
            ],
        }
    if tool == "forecast_month_end":
        return {
            "type": "stat",
            "title": "Projected month-end spend",
            "value": _f(out.get("projected_total")),
            "secondary": {"spent so far": _f(out.get("spent_to_date"))},
        }
    if tool == "budget_status":
        return {
            "type": "table",
            "title": "Budgets",
            "columns": ["category", "limit", "spent", "used %"],
            "rows": [
                [b.get("category"), _f(b.get("limit")), _f(b.get("spent")), _f(b.get("used_pct"))]
                for b in out.get("budgets", [])
            ],
        }
    if tool == "simulate_prepay_vs_invest":
        # rendered as an interactive card: the frontend re-runs the same deterministic maths
        # (POST /simulate/prepay-vs-invest) when the user moves an assumption slider
        return {"type": "what_if", "title": "Prepay the loan or invest?", "result": out}
    if tool == "project_sip":
        yearly = out.get("yearly", [])
        return {
            "type": "line_chart",
            "title": "SIP projection",
            "x": "year",
            "series": [
                {
                    "name": "value",
                    "points": [[f"Year {p['year']}", _f(p["value"])] for p in yearly],
                },
                {
                    "name": "invested",
                    "points": [[f"Year {p['year']}", _f(p["invested"])] for p in yearly],
                },
            ],
        }
    if tool == "monthly_cash_flow":
        return {
            "type": "bar_chart",
            "title": "Monthly cash flow",
            "grouped": True,
            "series_names": ["income", "spending"],
            "bars": [
                {"label": m["month"], "values": [_f(m["income"]), _f(m["spending"])]}
                for m in out.get("months", [])
            ],
        }
    if tool == "portfolio_summary":
        summary = out.get("summary", {})
        return {
            "type": "portfolio",
            "title": "Mutual fund portfolio",
            "summary": summary,
            "allocation": [
                {"label": a.get("key"), "value": _f(a.get("value")), "pct": _f(a.get("pct"))}
                for a in out.get("allocation_by_asset", [])
            ],
            "holdings": out.get("holdings", [])[:MAX_ROWS],
        }
    if tool == "list_holdings":
        return {
            "type": "table",
            "title": "Holdings",
            "columns": ["fund", "value", "invested", "gain %", "XIRR %"],
            "rows": [
                [
                    h.get("scheme_name"),
                    _f(h.get("current_value")),
                    _f(h.get("invested")),
                    h.get("unrealised_gain_pct"),
                    h.get("xirr_pct"),
                ]
                for h in out.get("holdings", [])[:MAX_ROWS]
            ],
        }
    if tool == "list_sips":
        return {
            "type": "table",
            "title": "SIPs",
            "columns": ["fund", "amount", "day", "since", "active"],
            "rows": [
                [
                    s.get("scheme_name"),
                    _f(s.get("amount")),
                    s.get("day_of_month"),
                    s.get("start"),
                    "yes" if s.get("active") else "no",
                ]
                for s in out.get("sips", [])[:MAX_ROWS]
            ],
        }
    if tool == "holding_details":
        h = out.get("holding", {})
        return {
            "type": "stat",
            "title": h.get("scheme_name") or "Holding",
            "value": _f(h.get("current_value")),
            "secondary": {
                "invested": _f(h.get("invested")),
                "gain": _f(h.get("unrealised_gain")),
            },
        }
    if tool == "capital_gains":
        return {
            "type": "capital_gains",
            "title": f"Capital gains, FY {out.get('summary', {}).get('fy', '')}".strip(", "),
            "summary": out.get("summary", {}),
            "taxable": out.get("taxable", []),
            "sales": out.get("sales", [])[:MAX_ROWS],
        }
    if tool == "tax_harvest":
        return {
            "type": "tax_harvest",
            "title": "Tax harvesting",
            "summary": out.get("summary", {}),
            "steps": out.get("steps", [])[:MAX_ROWS],
            "funds": out.get("funds", [])[:MAX_ROWS],
        }
    if tool == "portfolio_health":
        return {
            "type": "portfolio_health",
            "title": "Portfolio health check",
            "headline": out.get("headline"),
            "summary": out.get("summary", {}),
            "findings": out.get("findings", [])[:6],
        }
    if tool == "goal_plan_status":
        return {
            "type": "goal_plan",
            "title": "Goal planner",
            "headline": out.get("headline"),
            "goals": out.get("goals", [])[:MAX_ROWS],
            "total_required_sip": out.get("total_required_sip"),
            "total_current_sip": out.get("total_current_sip"),
        }
    if tool == "insurance_check":
        return {
            "type": "insurance",
            "title": "Insurance check",
            "headline": out.get("headline"),
            "life": out.get("life", {}),
            "health": out.get("health", {}),
        }
    if tool == "emergency_fund":
        return {
            "type": "emergency",
            "title": "Emergency fund",
            "headline": out.get("headline"),
            "summary": out.get("summary", {}),
            "tiers": out.get("tiers", []),
        }
    if tool == "family_overview":
        return {
            "type": "family",
            "title": "Family",
            "headline": out.get("headline"),
            "combined": out.get("combined", {}),
            "members": out.get("members", [])[:MAX_ROWS],
        }
    if tool == "upcoming_payments":
        return {
            "type": "upcoming",
            "title": "Upcoming payments",
            "headline": out.get("headline"),
            "summary": out.get("summary", {}),
            "items": out.get("items", [])[:8],
        }
    if tool == "retirement_status":
        return {
            "type": "retirement",
            "title": "Retirement plan",
            "headline": out.get("headline"),
            "summary": out.get("summary", {}),
            "options": out.get("options", []),
        }
    if tool == "required_sip":
        keys = ("months", "target_today", "target_future", "required_sip")
        return {
            "type": "sip_calc",
            "title": "Required SIP",
            "headline": out.get("headline"),
            **{k: out.get(k) for k in keys},
            "required_sip_no_step_up": out.get("required_sip_no_step_up"),
            "last_year_sip": out.get("last_year_sip"),
            "total_invested": out.get("total_invested"),
            "step_up_pct": out.get("step_up_pct"),
            "expected_return_pct": out.get("expected_return_pct"),
            "inflation_pct": out.get("inflation_pct"),
        }
    if tool == "net_worth_status":
        return {
            "type": "net_worth",
            "title": "Net worth",
            "headline": out.get("headline"),
            "summary": out.get("summary", {}),
            "allocation": out.get("allocation", []),
            "trend": out.get("trend", []),
        }
    if tool == "tax_saver_status":
        return {
            "type": "tax_saver",
            "title": f"Income tax, FY {out.get('summary', {}).get('fy', '')}".strip(", "),
            "headline": out.get("headline"),
            "summary": out.get("summary", {}),
            "sections": out.get("sections", []),
            "comparison": out.get("comparison"),
        }
    if tool == "compare_regimes":
        return {
            "type": "tax_saver",
            "title": "Old vs new regime (what-if)",
            "headline": out.get("headline"),
            "summary": {},
            "sections": [],
            "comparison": {
                "old": {"tax": out.get("old_tax")},
                "new": {"tax": out.get("new_tax")},
                "better": out.get("better"),
                "saving": out.get("saving"),
            },
        }
    if tool == "run_safe_sql":
        return {
            "type": "table",
            "title": out.get("explanation") or "Query result",
            "columns": out.get("columns", []),
            "rows": out.get("rows", [])[:MAX_ROWS],
            "sql": out.get("sql"),
        }
    return None


def proposal_card(proposal: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "proposal_card",
        "proposal_id": proposal.get("id"),
        "tool": proposal.get("tool"),
        "summary": proposal.get("summary"),
        "details": proposal.get("details", {}),
    }


_ID_KEYS = ("transaction_ids", "top_transaction_ids")


def citations(ledger: Sequence[Mapping[str, Any]], limit: int = 12) -> list[dict[str, str]]:
    """Tool results first (each answer cites the computations it used), then transactions."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(cid: str, label: str) -> None:
        if cid not in seen and len(out) < limit:
            seen.add(cid)
            out.append({"id": cid, "label": label})

    for entry in ledger:
        if entry.get("ok"):
            add(f"tool:{entry['id']}", entry["tool"])
    for entry in ledger:
        data = entry.get("output") or {}
        for key in _ID_KEYS:
            for tid in data.get(key, []) or []:
                add(f"txn:{tid}", "transaction")
        for passage in data.get("results", []) or []:
            if isinstance(passage, dict) and passage.get("chunk_id"):
                label = passage.get("title", "source")
                if passage.get("section"):
                    label = f"{label} — {str(passage['section']).split(' > ')[-1]}"
                add(f"chunk:{passage['chunk_id']}", label)
        for txn in data.get("transactions", []) or data.get("largest_transactions", []) or []:
            if isinstance(txn, dict) and txn.get("id"):
                label = f"{txn.get('posted_at', '')} {txn.get('merchant') or ''}".strip()
                add(f"txn:{txn['id']}", label or "transaction")
    return out
