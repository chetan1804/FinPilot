"""Mutual fund parsers: AMFI NAV file, CAS text and PDF, CSV template, import hashes."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.ingest.mf import (
    CSV_TEMPLATE,
    CasPasswordError,
    MfFormatError,
    classify_cas,
    parse_amfi_navs,
    parse_cas_pdf,
    parse_cas_text,
    parse_mf_csv,
)
from tests.pdf_util import CAS_LINES, text_pdf

AMFI_HEADER = (
    "Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;"
    "Net Asset Value;Date"
)
AMFI = (
    AMFI_HEADER
    + """

Open Ended Schemes(Equity Scheme - Large Cap Fund)

Test Mutual Fund

100001;INF000TEST01;-;Test Bluechip Fund - Direct Plan - Growth;123.4567;11-Dec-2026
100002;INF000TEST03;INF000TEST04;Test Bluechip Fund - IDCW;23.1000;11-Dec-2026
100003;INF000TEST05;;Test Closed Fund;N.A.;11-Dec-2026

Open Ended Schemes(Debt Scheme - Liquid Fund)

Other Mutual Fund

100004;INF000TEST02;-;Test Liquid Fund - Direct Plan - Growth;2051.25;10-Dec-2026
"""
)


def test_parse_amfi_navs() -> None:
    navs = {n.isin: n for n in parse_amfi_navs(AMFI)}
    assert set(navs) == {"INF000TEST01", "INF000TEST03", "INF000TEST04", "INF000TEST02"}
    a = navs["INF000TEST01"]
    assert a.amfi_code == "100001" and a.nav == Decimal("123.4567")
    assert a.nav_date == date(2026, 12, 11)
    assert a.category == "Equity Scheme - Large Cap Fund" and a.amc == "Test Mutual Fund"
    liquid = navs["INF000TEST02"]
    assert liquid.category == "Debt Scheme - Liquid Fund" and liquid.amc == "Other Mutual Fund"
    assert navs["INF000TEST04"].name == "Test Bluechip Fund - IDCW"


def test_parse_cas_text() -> None:
    st = parse_cas_text("\n".join(CAS_LINES))
    assert st.kind == "cas"
    assert len(st.records) == 5
    first = st.records[0]
    assert first.isin == "INF000TEST01"
    assert first.scheme_name == "Test Flexi Cap Fund - Direct Plan - Growth"
    assert first.folio == "1234567 / 89"
    assert first.txn_type == "sip" and first.amount == Decimal("5000.00")
    assert first.units == Decimal("100.0000") and first.nav == Decimal("50.0000")
    redemption = st.records[3]
    assert redemption.txn_type == "redemption"
    assert redemption.units == Decimal("-50.0000") and redemption.amount == Decimal("2800.00")
    liquid = st.records[4]
    assert liquid.isin == "INF000TEST02" and liquid.scheme_name.startswith("Test Liquid Fund")
    assert liquid.folio == "99887766" and liquid.txn_type == "purchase"
    assert liquid.nav == Decimal("2000.0000")
    assert st.navs == [
        ("INF000TEST01", date(2026, 11, 30), Decimal("60.0000")),
        ("INF000TEST02", date(2026, 11, 30), Decimal("2050.0000")),
    ]
    assert st.errors == []


def test_parse_cas_text_rejects_non_statements() -> None:
    with pytest.raises(MfFormatError):
        parse_cas_text("Dear customer, your bank statement is attached.")


def test_cas_transaction_before_scheme_is_reported() -> None:
    lines = ["05-Jan-2026 Purchase 5,000.00 100.0000 50.0000 100.0000", *CAS_LINES]
    st = parse_cas_text("\n".join(lines))
    assert st.errors and st.errors[0]["line"] == 1


@pytest.mark.parametrize(
    ("desc", "units", "expected"),
    [
        ("Purchase - Systematic - via BSE", Decimal(1), "sip"),
        ("SIP Purchase Instalment 3/60", Decimal(1), "sip"),
        ("Additional Purchase", Decimal(1), "purchase"),
        ("Redemption", Decimal(-1), "redemption"),
        ("Switch-In from Liquid Fund", Decimal(1), "switch_in"),
        ("Switch Out to Equity Fund", Decimal(-1), "switch_out"),
        ("IDCW Reinvestment", Decimal(1), "dividend_reinvest"),
        ("*** Unknown ***", Decimal(-1), "redemption"),
    ],
)
def test_classify_cas(desc: str, units: Decimal, expected: str) -> None:
    assert classify_cas(desc, units) == expected


def test_parse_cas_pdf_with_password() -> None:
    data = text_pdf(CAS_LINES, password="s3cret")
    st = parse_cas_pdf(data, "s3cret")
    assert len(st.records) == 5
    with pytest.raises(CasPasswordError):
        parse_cas_pdf(data, None)
    with pytest.raises(CasPasswordError):
        parse_cas_pdf(data, "wrong")


def test_parse_cas_pdf_unencrypted_and_garbage() -> None:
    assert len(parse_cas_pdf(text_pdf(CAS_LINES), None).records) == 5
    with pytest.raises(MfFormatError):
        parse_cas_pdf(b"%PDF-1.4 not really", None)


def test_parse_csv_template_and_aliases() -> None:
    data = (
        CSV_TEMPLATE
        + "2026-02-05,inf000000001,,12345678,SELL,1000,19.5,51.2821\n"
        + "05-03-2026,INF000000002,Other Fund,,buy,2000,40,50,Test AMC\n"
    ).encode()
    data = data.replace(b"nav\n", b"nav,amc\n", 1)
    st = parse_mf_csv(data)
    assert [r.txn_type for r in st.records] == ["sip", "redemption", "purchase"]
    assert st.records[1].units == Decimal("-19.5") and st.records[1].isin == "INF000000001"
    assert st.records[1].scheme_name == "INF000000001"  # no name given
    assert st.records[2].folio == "-" and st.records[2].txn_date == date(2026, 3, 5)
    assert st.scheme_meta == {"INF000000002": {"amc": "Test AMC"}}


def test_parse_csv_errors() -> None:
    with pytest.raises(MfFormatError, match="missing columns"):
        parse_mf_csv(b"date,amount\n2026-01-01,5\n")
    bad = (
        b"date,isin,scheme_name,folio,type,amount,units,nav\n"
        b"2026-01-01,NOTANISIN,x,1,buy,5,1,5\n"
        b"2026-01-01,INF000000001,x,1,gift,5,1,5\n"
        b"2026-01-01,INF000000001,x,1,buy,5,0,5\n"
        b"2026-01-01,INF000000001,x,1,buy,5,1,0\n"
        b"someday,INF000000001,x,1,buy,5,1,5\n"
        b"2026-01-01,INF000000001,x,1,buy,5,1,5\n"
    )
    st = parse_mf_csv(bad)
    assert len(st.records) == 1
    assert [e["line"] for e in st.errors] == [2, 3, 4, 5, 6]
    with pytest.raises(MfFormatError):
        parse_mf_csv(b"\xff\xfe\x00")
    with pytest.raises(MfFormatError, match="no valid rows"):
        parse_mf_csv(b"date,isin,scheme_name,folio,type,amount,units,nav\n")


def test_import_hashes_are_stable_and_keep_true_repeats() -> None:
    row = "2026-01-05,INF000000001,X,1,sip,5000,100,50\n"
    csv = ("date,isin,scheme_name,folio,type,amount,units,nav\n" + row + row).encode()
    a = parse_mf_csv(csv).import_hashes("user-1")
    b = parse_mf_csv(csv).import_hashes("user-1")
    assert a == b and len(set(a)) == 2
    assert parse_mf_csv(csv).import_hashes("user-2") != a
