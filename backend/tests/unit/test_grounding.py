from __future__ import annotations

from app.agents.grounding import check_grounding, extract_numbers

SUMMARY = {
    "period": {"start": "2026-10-01", "end": "2026-10-31"},
    "total": "132365.40",
    "transaction_count": 61,
    "groups": [
        {"key": "Travel", "total": "38420.00", "count": 4, "share_pct": "29.03"},
        {"key": "Shopping", "total": "21500.00", "count": 6, "share_pct": "16.24"},
    ],
}
COMPARE = {"total_a": "78210.10", "total_b": "132365.40", "delta": "54155.30", "delta_pct": "69.24"}


def test_extracts_money_percent_and_skips_dates_and_counts() -> None:
    text = (
        "In October 2026 (2026-10-01 to 31 Oct) your top 3 categories cost ₹38,420.00, "
        "Rs 21500 and 16.2%; 1.3 lakh overall; on 5th November you paid 61 bills."
    )
    nums = {n.text: n for n in extract_numbers(text)}
    assert set(nums) == {"₹38,420.00", "Rs 21500", "16.2%", "1.3 lakh", "61"}
    assert nums["1.3 lakh"].value == 130_000 and nums["1.3 lakh"].tolerance == 5_000
    assert nums["16.2%"].is_percent and nums["₹38,420.00"].is_money


def test_direct_and_rounded_numbers_are_grounded() -> None:
    answer = (
        "You spent ₹1,32,365.40 across 61 transactions. Travel was ₹38,420 (29%) and "
        "shopping ₹21.5k, about 16.24% of spend."
    )
    report = check_grounding(answer, [SUMMARY])
    assert report.grounded, report.ungrounded


def test_whitelisted_derivations() -> None:
    # difference, sum, percentage change computed from the tool values
    answer = (
        "Spending rose by ₹54,155.30 (69.2%) versus September. Travel and shopping "
        "together were ₹59,920. Travel was ₹16,920 more than shopping."
    )
    report = check_grounding(answer, [SUMMARY, COMPARE])
    assert report.grounded, report.ungrounded
    assert report.derived["₹59,920"] == "sum"
    assert report.derived["₹16,920"] == "difference"


def test_invented_numbers_are_flagged() -> None:
    answer = "You spent ₹1,45,000 in October, 12.5% more than usual, mostly on 17 flights."
    report = check_grounding(answer, [SUMMARY])
    assert not report.grounded
    assert report.ungrounded == ["₹1,45,000", "12.5%", "17"]


def test_no_numbers_is_grounded_and_empty_sources_fail() -> None:
    assert check_grounding("Your spending looks steady.", []).grounded
    assert not check_grounding("You spent ₹500.", []).grounded


def test_identifiers_and_negative_values() -> None:
    report = check_grounding(
        "Refund of -₹649 noted (prompt v2, id txn_8812).", [{"amount": "-649.00"}]
    )
    assert report.grounded
    assert report.checked == ["₹649"]  # the id and version digits are not money claims


def test_strip_ungrounded_keeps_layout() -> None:
    from app.agents.nodes import UNVERIFIED_MESSAGE, strip_ungrounded

    text = "### Subscriptions\n- Netflix rose to ₹799.\n- Total is ₹5,000. Watch it.\n\nThat's all."
    assert strip_ungrounded(text, ["₹5,000"]) == (
        "### Subscriptions\n- Netflix rose to ₹799.\n- Watch it.\n\nThat's all."
    )
    assert strip_ungrounded("₹1", ["₹1"]) == UNVERIFIED_MESSAGE
