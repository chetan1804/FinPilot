"""Chat UI payloads for the portfolio and tax tools (ADR-0017, ADR-0018)."""

from __future__ import annotations

from app.agents.ui import ui_payload


def test_portfolio_summary_becomes_a_portfolio_card() -> None:
    out = {
        "summary": {"current_value": "802924", "xirr_pct": "13.6"},
        "allocation_by_asset": [{"key": "equity", "value": "707486", "pct": "88.11"}],
        "holdings": [{"scheme_name": "A"}],
    }
    ui = ui_payload("portfolio_summary", out)
    assert ui is not None and ui["type"] == "portfolio"
    assert ui["summary"] == out["summary"]
    assert ui["allocation"] == [{"label": "equity", "value": 707486.0, "pct": 88.11}]
    assert ui["holdings"] == [{"scheme_name": "A"}]


def test_holdings_and_sips_are_tables() -> None:
    holdings = ui_payload(
        "list_holdings",
        {
            "holdings": [
                {
                    "scheme_name": "A",
                    "current_value": "100",
                    "invested": "80",
                    "unrealised_gain_pct": "25.0",
                    "xirr_pct": None,
                }
            ]
        },
    )
    assert holdings is not None and holdings["rows"] == [["A", 100.0, 80.0, "25.0", None]]
    sips = ui_payload(
        "list_sips",
        {
            "sips": [
                {
                    "scheme_name": "A",
                    "amount": "5000",
                    "day_of_month": 7,
                    "start": "2024-01-08",
                    "active": False,
                }
            ]
        },
    )
    assert sips is not None and sips["rows"] == [["A", 5000.0, 7, "2024-01-08", "no"]]


def test_holding_details_is_a_stat() -> None:
    ui = ui_payload(
        "holding_details",
        {"holding": {"scheme_name": "A", "current_value": "100", "invested": "80",
                     "unrealised_gain": "20"}},
    )  # fmt: skip
    assert ui == {
        "type": "stat",
        "title": "A",
        "value": 100.0,
        "secondary": {"invested": 80.0, "gain": 20.0},
    }


def test_tax_tools_become_tax_cards() -> None:
    gains = ui_payload(
        "capital_gains",
        {"summary": {"fy": "2025-26", "estimated_tax": "900"}, "taxable": [], "sales": [{}] * 40},
    )
    assert gains is not None and gains["type"] == "capital_gains"
    assert gains["title"] == "Capital gains, FY 2025-26" and len(gains["sales"]) == 25
    harvest = ui_payload(
        "tax_harvest", {"summary": {"room": "107000"}, "steps": [{"gain": "51000"}], "funds": []}
    )
    assert harvest is not None and harvest["type"] == "tax_harvest"
    assert harvest["steps"] == [{"gain": "51000"}] and harvest["summary"]["room"] == "107000"


def test_tax_saver_tools_become_a_tax_saver_card() -> None:
    status = ui_payload(
        "tax_saver_status",
        {"headline": "80C: ...", "summary": {"fy": "2026-27", "used_80c": "86400"},
         "sections": [], "comparison": {"better": "new"}},
    )  # fmt: skip
    assert status is not None and status["type"] == "tax_saver"
    assert status["title"] == "Income tax, FY 2026-27" and status["headline"] == "80C: ..."
    what_if = ui_payload(
        "compare_regimes",
        {"headline": "On a salary", "old_tax": "305323", "new_tax": "138773", "better": "new",
         "saving": "166550"},
    )  # fmt: skip
    assert what_if is not None and what_if["comparison"]["old"] == {"tax": "305323"}
    assert what_if["comparison"]["saving"] == "166550"


def test_net_worth_status_becomes_a_net_worth_card() -> None:
    ui = ui_payload(
        "net_worth_status",
        {"headline": "Net worth: ₹10", "summary": {"net_worth": "10"},
         "allocation": [{"label": "Debt"}], "trend": [{"month": "2026-12"}], "lines": []},
    )  # fmt: skip
    assert ui is not None and ui["type"] == "net_worth" and ui["headline"] == "Net worth: ₹10"
    assert ui["trend"] == [{"month": "2026-12"}] and "lines" not in ui


def test_portfolio_health_becomes_a_health_card() -> None:
    findings = [{"title": str(i)} for i in range(8)]
    ui = ui_payload("portfolio_health", {"headline": "Health", "summary": {}, "findings": findings})
    assert ui is not None and ui["type"] == "portfolio_health" and len(ui["findings"]) == 6


def test_goal_tools_become_cards() -> None:
    ui = ui_payload("goal_plan_status", {"headline": "Goals", "goals": [{"name": "Car"}]})
    assert ui is not None and ui["type"] == "goal_plan" and ui["goals"] == [{"name": "Car"}]
    calc = ui_payload("required_sip", {"headline": "SIP", "required_sip": "14619", "months": 180})
    assert calc is not None and calc["type"] == "sip_calc" and calc["required_sip"] == "14619"


def test_retirement_becomes_a_card() -> None:
    ui = ui_payload("retirement_status", {"headline": "R", "summary": {"status": "behind"}})
    assert ui is not None and ui["type"] == "retirement" and ui["summary"]["status"] == "behind"


def test_upcoming_payments_become_a_card() -> None:
    items = [{"date": "2026-12-10", "name": f"P{i}"} for i in range(12)]
    ui = ui_payload("upcoming_payments", {"headline": "U", "summary": {"days": 30}, "items": items})
    assert ui is not None and ui["type"] == "upcoming" and len(ui["items"]) == 8


def test_insurance_check_becomes_a_card() -> None:
    out = {"headline": "I", "life": {"status": "short"}, "health": {"status": "none"}}
    ui = ui_payload("insurance_check", out)
    assert ui is not None and ui["type"] == "insurance" and ui["life"]["status"] == "short"


def test_emergency_and_family_become_cards() -> None:
    ui = ui_payload("emergency_fund", {"headline": "E", "summary": {"status": "low"}, "tiers": []})
    assert ui is not None and ui["type"] == "emergency" and ui["summary"]["status"] == "low"
    ui = ui_payload(
        "family_overview", {"headline": "F", "combined": {}, "members": [{"name": "A"}]}
    )
    assert ui is not None and ui["type"] == "family" and ui["members"] == [{"name": "A"}]
