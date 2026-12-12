"""Find tax-saving payments in a user's own records (ADR-0019).

Bank transactions are matched on their description; ELSS purchases come from the fund
transactions (the bank shows only a broker SIP debit, which also buys non-ELSS funds, so that
debit is never counted). Every match is a suggestion: the user can rule it out or add what FinPilot
can't see (EPF, home-loan principal and interest, rent receipts).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

_I = re.IGNORECASE

#: (section, label, pattern). Order matters: the first match wins.
BANK_RULES: list[tuple[str, str, re.Pattern[str]]] = [
    ("80D_self", "Health insurance premium", re.compile(
        r"star health|niva bupa|max bupa|care health|religare health|hdfc ergo|icici lombard|"
        r"aditya birla health|manipal ?cigna|mediclaim|health insurance", _I)),
    ("80C", "Life insurance premium", re.compile(
        r"\blic\b|life insurance|hdfc life|icici pru(?:dential)? life|sbi life|max life|"
        r"tata aia|bajaj allianz life|kotak life", _I)),
    ("80C", "PPF deposit", re.compile(r"\bppf\b|public provident", _I)),
    ("80C", "Sukanya Samriddhi deposit", re.compile(r"sukanya", _I)),
    ("80C", "Tuition fees", re.compile(r"school fee|tuition fee", _I)),
    ("80CCD1B", "NPS contribution", re.compile(
        r"\bnps\b|national pension|protean cra|nsdl cra|kfin(?:tech)? cra", _I)),
]  # fmt: skip

_SAVINGS_INTEREST = re.compile(r"\bsb int|savings? (?:a/?c )?int(?:erest)?|int\.? pd", _I)
_ELSS = re.compile(r"\belss\b|tax saver", _I)


@dataclass(frozen=True)
class BankTxn:
    key: str  # stable id, e.g. "txn:<uuid>"
    posted_at: date
    amount: float  # signed: debits negative
    description: str
    category: str | None


@dataclass(frozen=True)
class FundTxn:
    key: str
    txn_date: date
    amount: float  # money paid in, positive
    scheme_name: str
    category: str | None
    inflow: bool


@dataclass(frozen=True)
class Detected:
    key: str
    section: str
    label: str
    amount: float
    on: date
    evidence: str  # what it matched, shown to the user


def detect_bank(txns: Iterable[BankTxn]) -> list[Detected]:
    out = []
    for t in txns:
        if t.amount >= 0:
            continue
        for section, label, pattern in BANK_RULES:
            if pattern.search(t.description):
                out.append(Detected(t.key, section, label, -t.amount, t.posted_at, t.description))
                break
    return out


def detect_elss(txns: Iterable[FundTxn]) -> list[Detected]:
    return [
        Detected(t.key, "80C", "ELSS investment", t.amount, t.txn_date, t.scheme_name)
        for t in txns
        if t.inflow and t.amount > 0 and any(_ELSS.search(x or "") for x in (t.category,
                                                                           t.scheme_name))
    ]  # fmt: skip


def is_savings_interest(t: BankTxn) -> bool:
    return t.amount > 0 and (
        t.category == "Interest" or bool(_SAVINGS_INTEREST.search(t.description))
    )


@dataclass(frozen=True)
class SalaryEstimate:
    annual: float
    months_seen: int
    monthly_average: float


def estimate_salary(txns: Iterable[BankTxn]) -> SalaryEstimate | None:
    """Take-home salary credits so far this year, extended to 12 months. Take-home is lower than
    gross salary (PF, TDS and professional tax are already deducted), so this is a floor."""
    credits = [t for t in txns if t.amount > 0 and t.category == "Salary"]
    if not credits:
        return None
    months = {(t.posted_at.year, t.posted_at.month) for t in credits}
    avg = sum(t.amount for t in credits) / len(months)
    return SalaryEstimate(avg * 12, len(months), avg)
