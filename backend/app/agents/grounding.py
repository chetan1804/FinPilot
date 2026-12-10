"""Deterministic numeric grounding (brief §3.2, ADR-0007).

Every number in a final answer must appear in that turn's tool results, or be derivable from
them by a whitelisted computation: absolute value, sum or difference of two values, ratio as a
percentage, percentage change, or simple rounding of any of these. Anything else is reported as
ungrounded, and the critic asks for a rewrite.

Not checked (they are not claims about the user's money): calendar dates, years, and small bare
counting words like "top 3" (integers <= 12 with no currency sign, decimals or percent).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

import numpy as np

_MONTHS = (
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|"
    r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?"
)
_DATE_PATTERNS = [
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),
    re.compile(r"\b\d{4}-\d{2}\b"),
    re.compile(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b"),
    re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{_MONTHS})\b,?(?:\s+\d{{4}})?", re.I),
    re.compile(rf"\b(?:{_MONTHS})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b,?(?:\s+\d{{4}})?", re.I),
    re.compile(rf"\b(?:{_MONTHS})\.?\s*'?\d{{2,4}}\b", re.I),
    re.compile(r"\b(?:19|20)\d{2}\b"),
    re.compile(r"\bQ[1-4]\b", re.I),
]
_NUMBER = re.compile(
    r"(?P<cur>₹|rs\.?\s?|inr\s?)?(?P<sign>[-\u2212])?(?P<num>\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"\s?(?P<suffix>%|percent\b|k\b|lakh\b|lakhs\b|l\b|cr\b|crore\b|crores\b)?",
    re.I,
)
_SCALE = {
    "k": 1_000,
    "l": 100_000,
    "lakh": 100_000,
    "lakhs": 100_000,
    "cr": 10_000_000,
    "crore": 10_000_000,
    "crores": 10_000_000,
}
SMALL_COUNT_MAX = 12
MAX_VALUES_FOR_PAIRS = 600


@dataclass(frozen=True)
class AnswerNumber:
    text: str
    value: float
    tolerance: float
    is_percent: bool
    is_money: bool


@dataclass
class GroundingReport:
    grounded: bool
    checked: list[str] = field(default_factory=list)
    ungrounded: list[str] = field(default_factory=list)
    derived: dict[str, str] = field(default_factory=dict)


def extract_numbers(text: str) -> list[AnswerNumber]:
    cleaned = text
    for pattern in _DATE_PATTERNS:
        cleaned = pattern.sub(" ", cleaned)
    out: list[AnswerNumber] = []
    for m in _NUMBER.finditer(cleaned):
        raw = m.group("num")
        start = m.start("num")
        # part of an identifier like "txn_42" or "v2"
        if start > 0 and (cleaned[start - 1].isalpha() or cleaned[start - 1] == "_"):
            continue
        digits = raw.replace(",", "")
        decimals = len(digits.split(".")[1]) if "." in digits else 0
        value = float(digits)
        suffix = (m.group("suffix") or "").lower()
        is_percent = suffix in ("%", "percent")
        is_money = bool(m.group("cur")) or suffix in _SCALE
        scale = _SCALE.get(suffix, 1)
        if m.group("sign"):
            value = -value
        if not (is_percent or is_money) and decimals == 0 and abs(value) <= SMALL_COUNT_MAX:
            continue
        # tolerance = half a unit of the last displayed digit (so rounding is accepted)
        tolerance = 0.5 * (10**-decimals) * scale
        out.append(AnswerNumber(m.group(0).strip(), value * scale, tolerance, is_percent, is_money))
    return out


def _numbers_in(obj: Any) -> Iterable[float]:
    if isinstance(obj, bool) or obj is None:
        return
    if isinstance(obj, (int, float, Decimal)):
        yield float(obj)
    elif isinstance(obj, str):
        s = obj.strip()
        if s and len(s) < 32 and (s[0].isdigit() or s[0] in "-."):
            try:
                yield float(Decimal(s))
                return
            except (InvalidOperation, ValueError):
                pass
        if len(s) >= 8:  # retrieved passages and summaries: numbers written in the text count
            for n in extract_numbers(s):
                yield n.value
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _numbers_in(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _numbers_in(v)


def source_values(tool_outputs: Iterable[Any]) -> np.ndarray:
    values: set[float] = set()
    for output in tool_outputs:
        for v in _numbers_in(output):
            values.add(round(v, 6))
            values.add(round(abs(v), 6))
    return np.array(sorted(values), dtype=np.float64)


def _close(target: float, candidates: np.ndarray, tol: float) -> bool:
    return bool(candidates.size) and bool(np.any(np.abs(candidates - target) <= tol + 1e-9))


def _derivation(n: AnswerNumber, vals: np.ndarray) -> str | None:
    x, tol = n.value, n.tolerance
    if _close(x, vals, tol) or _close(abs(x), vals, tol):
        return "direct"
    if vals.size == 0:
        return None
    pool = vals if vals.size <= MAX_VALUES_FOR_PAIRS else vals[-MAX_VALUES_FOR_PAIRS:]
    a = pool[:, None]
    b = pool[None, :]
    if _close(abs(x), np.abs(a - b).ravel(), tol):
        return "difference"
    if _close(abs(x), (a + b).ravel(), tol):
        return "sum"
    if n.is_percent or not n.is_money:
        with np.errstate(divide="ignore", invalid="ignore"):
            safe_b = np.where(b != 0, b, np.nan)
            ratio = (a / safe_b).ravel()
            percent = ratio * 100
            change = ((a - b) / safe_b * 100).ravel()
        if any(_close(abs(x), np.abs(c[np.isfinite(c)]), tol) for c in (percent, change)):
            return "percentage"
        if not n.is_percent and _close(abs(x), np.abs(ratio[np.isfinite(ratio)]), tol):
            return "ratio"
    return None


def check_grounding(answer: str, tool_outputs: Iterable[Any]) -> GroundingReport:
    numbers = extract_numbers(answer)
    vals = source_values(tool_outputs)
    report = GroundingReport(grounded=True)
    for n in numbers:
        report.checked.append(n.text)
        how = _derivation(n, vals)
        if how is None:
            report.ungrounded.append(n.text)
        elif how != "direct":
            report.derived[n.text] = how
    report.grounded = not report.ungrounded
    return report
