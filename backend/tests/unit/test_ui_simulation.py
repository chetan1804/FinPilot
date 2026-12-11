from __future__ import annotations

from app.agents.ui import ui_payload


def test_prepay_result_becomes_an_interactive_card() -> None:
    out = {"kind": "prepay_vs_invest", "yearly": []}
    ui = ui_payload("simulate_prepay_vs_invest", out)
    assert ui == {"type": "what_if", "title": "Prepay the loan or invest?", "result": out}


def test_sip_is_a_two_series_line_chart() -> None:
    out = {
        "yearly": [
            {"year": 1, "invested": "120000", "value": "126809"},
            {"year": 2, "invested": "240000", "value": "269700"},
        ]
    }
    ui = ui_payload("project_sip", out)
    assert ui is not None and ui["type"] == "line_chart"
    assert [s["name"] for s in ui["series"]] == ["value", "invested"]
    assert ui["series"][0]["points"] == [["Year 1", 126809.0], ["Year 2", 269700.0]]


def test_cash_flow_is_a_grouped_bar_chart() -> None:
    out = {"months": [{"month": "2026-11", "income": "90000", "spending": "61000"}]}
    ui = ui_payload("monthly_cash_flow", out)
    assert ui is not None and ui["type"] == "bar_chart" and ui["grouped"]
    assert ui["bars"] == [{"label": "2026-11", "values": [90000.0, 61000.0]}]
