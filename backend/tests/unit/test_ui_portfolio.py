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
