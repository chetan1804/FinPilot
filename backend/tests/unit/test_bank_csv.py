from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.ingest.bank_csv import CsvFormatError, parse_amount, parse_csv

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "csv"


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        ("1,45,000.00", Decimal("145000.00")),
        ("₹ 412", Decimal(412)),
        ("(250.50)", Decimal("-250.50")),
        ("1,000.00 Dr", Decimal("-1000.00")),
        ("500 CR", Decimal(500)),
        ("", None),
        ("-", None),
    ],
)
def test_parse_amount(raw: str, value: Decimal | None) -> None:
    assert parse_amount(raw) == value


def test_parse_amount_rejects_garbage() -> None:
    with pytest.raises(ValueError, match="not an amount"):
        parse_amount("twelve")


def test_hdfc_autodetect_with_preamble() -> None:
    result = parse_csv((FIX / "hdfc_sample.csv").read_bytes())
    assert result.mapper == "hdfc"
    assert len(result.rows) == 6
    salary = result.rows[0]
    assert salary.posted_at == date(2026, 11, 1)
    assert salary.amount == Decimal("145000.00")
    rent = result.rows[1]
    assert rent.amount == Decimal("-28000.00")
    assert rent.merchant_norm == "nobroker rent"
    assert [e["line"] for e in result.errors] == [12]
    assert result.skipped == 2


def test_identical_rows_get_distinct_occurrence_index() -> None:
    rows = parse_csv((FIX / "hdfc_sample.csv").read_bytes()).rows
    swiggy = [r for r in rows if r.merchant_norm == "swiggy"]
    assert [r.occurrence for r in swiggy] == [0, 1]
    assert swiggy[0].import_hash("u", "a") != swiggy[1].import_hash("u", "a")
    # stable across runs (idempotent re-import)
    assert swiggy[0].import_hash("u", "a") == parse_csv(
        (FIX / "hdfc_sample.csv").read_bytes()
    ).rows[2].import_hash("u", "a")


def test_sbi_format() -> None:
    result = parse_csv((FIX / "sbi_sample.csv").read_text())
    assert result.mapper == "sbi"
    assert [r.amount for r in result.rows] == [Decimal("-523.50"), Decimal("95000")]
    assert result.rows[0].posted_at == date(2026, 11, 3)


def test_generic_semicolon_signed_amounts() -> None:
    result = parse_csv((FIX / "generic_sample.csv").read_text())
    assert result.mapper == "generic"
    assert [r.amount for r in result.rows] == [Decimal("-845.20"), Decimal("1299.00")]


def test_unknown_format() -> None:
    with pytest.raises(CsvFormatError):
        parse_csv("foo,bar\n1,2\n")


def test_forced_mapper_must_exist() -> None:
    with pytest.raises(CsvFormatError, match="unknown mapper"):
        parse_csv("x", mapper_name="nope")
