"""Bank statement CSV parsing with configurable column mappers (config/bank_mappers/*.yaml).

Pure functions: no DB, no I/O beyond reading mapper files. Produces `ParsedRow`s with signed
Decimal amounts (negative = debit) and a per-file occurrence index used for idempotent import.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from app.core.text import normalize_merchant

DEFAULT_MAPPER_DIR = Path(__file__).resolve().parents[3] / "config" / "bank_mappers"
_AMOUNT_JUNK = re.compile(r"[₹,\s]|INR|Rs\.?", re.I)


class MapperColumns(BaseModel):
    date: str
    description: str
    reference: str | None = None
    debit: str | None = None
    credit: str | None = None
    amount: str | None = None
    balance: str | None = None


class BankMapper(BaseModel):
    name: str
    label: str
    header_signature: list[str]
    columns: MapperColumns
    date_formats: list[str]
    skip_rows_matching: list[str] = Field(default_factory=list)

    def matches(self, header: list[str]) -> bool:
        normalized = {_norm_header(h) for h in header}
        return all(_norm_header(sig) in normalized for sig in self.header_signature)


@dataclass(frozen=True)
class ParsedRow:
    line: int
    posted_at: date
    amount: Decimal
    description: str
    reference: str | None
    merchant_norm: str
    occurrence: int = 0

    def import_hash(self, user_id: str, account_id: str) -> str:
        key = "|".join(
            [
                user_id,
                account_id,
                self.posted_at.isoformat(),
                f"{self.amount:.2f}",
                re.sub(r"\s+", " ", self.description.strip().lower()),
                str(self.occurrence),
            ]
        )
        return hashlib.sha256(key.encode()).hexdigest()


@dataclass
class ParseResult:
    mapper: str
    rows: list[ParsedRow] = field(default_factory=list)
    errors: list[dict[str, object]] = field(default_factory=list)
    skipped: int = 0


class CsvFormatError(ValueError):
    pass


def _norm_header(h: str) -> str:
    return re.sub(r"\s+", " ", h.replace("﻿", "")).strip().lower().replace(" )", ")")


@lru_cache(maxsize=4)
def load_mappers(directory: Path = DEFAULT_MAPPER_DIR) -> dict[str, BankMapper]:
    mappers: dict[str, BankMapper] = {}
    for path in sorted(directory.glob("*.yaml")):
        mapper = BankMapper.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        mappers[mapper.name] = mapper
    return mappers


def parse_amount(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    text = raw.strip()
    if text in ("", "-", "--"):
        return None
    negative = text.startswith("(") and text.endswith(")")
    suffix = text[-2:].upper()
    text = _AMOUNT_JUNK.sub("", text.strip("()"))
    if suffix in ("DR", "CR"):
        text = text[:-2]
    try:
        value = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"not an amount: {raw!r}") from exc
    if negative or suffix == "DR":
        value = -abs(value)
    return value


def parse_date(raw: str, formats: list[str]) -> date:
    text = raw.strip()
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognised date {raw!r} (expected one of {formats})")


def _find_header(
    lines: list[list[str]], mappers: dict[str, BankMapper], forced: str | None
) -> tuple[int, BankMapper]:
    candidates = [mappers[forced]] if forced else list(mappers.values())
    for index, row in enumerate(lines[:40]):  # banks put preamble rows above the header
        for mapper in candidates:
            if mapper.matches(row):
                return index, mapper
    names = forced or ", ".join(mappers)
    raise CsvFormatError(f"could not find a header row matching mapper(s): {names}")


def _cell(row: list[str], col: dict[str, int], name: str) -> str | None:
    index = col.get(name)
    return row[index] if index is not None and index < len(row) else None


def parse_csv(
    content: bytes | str,
    mapper_name: str | None = None,
    mappers: dict[str, BankMapper] | None = None,
) -> ParseResult:
    """Parse a bank CSV. Auto-detects the mapper from the header unless `mapper_name` is given."""
    mappers = mappers or load_mappers()
    if mapper_name is not None and mapper_name not in mappers:
        raise CsvFormatError(f"unknown mapper {mapper_name!r}; available: {', '.join(mappers)}")
    text = content.decode("utf-8-sig", errors="replace") if isinstance(content, bytes) else content
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    lines = list(csv.reader(io.StringIO(text), dialect))
    header_index, mapper = _find_header(lines, mappers, mapper_name)
    header = [_norm_header(h) for h in lines[header_index]]
    col = {
        name: header.index(_norm_header(value))
        for name, value in mapper.columns.model_dump().items()
        if value is not None and _norm_header(value) in header
    }
    skip = [re.compile(p, re.I) for p in mapper.skip_rows_matching]

    result = ParseResult(mapper=mapper.name)
    seen: Counter[tuple[date, Decimal, str]] = Counter()
    for offset, row in enumerate(lines[header_index + 1 :], start=header_index + 2):
        if not any(cell.strip() for cell in row):
            continue
        first = row[0].strip() if row else ""
        if any(p.search(first) for p in skip) or len(row) < len(header) // 2:
            result.skipped += 1
            continue
        try:
            posted = parse_date(_cell(row, col, "date") or "", mapper.date_formats)
            if "amount" in col:
                amount = parse_amount(_cell(row, col, "amount"))
            else:
                debit, credit = (
                    parse_amount(_cell(row, col, "debit")),
                    parse_amount(_cell(row, col, "credit")),
                )
                if debit and credit:
                    raise ValueError("row has both a debit and a credit")
                amount = -abs(debit) if debit else (abs(credit) if credit else None)
            if amount is None or amount == 0:
                raise ValueError("row has no amount")
            description = re.sub(r"\s+", " ", (_cell(row, col, "description") or "").strip())
            if not description:
                raise ValueError("row has no description")
        except (ValueError, IndexError) as exc:
            result.errors.append({"line": offset, "error": str(exc)})
            continue
        key = (posted, amount, description.lower())
        occurrence = seen[key]
        seen[key] += 1
        reference = (_cell(row, col, "reference") or "").strip() or None
        result.rows.append(
            ParsedRow(
                offset,
                posted,
                amount,
                description,
                reference,
                normalize_merchant(description),
                occurrence,
            )
        )
    return result
