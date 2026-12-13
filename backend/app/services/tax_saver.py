"""Tax saver (ADR-0019): deductions found in the user's records, what they entered, 80C progress
and old vs new regime for a financial year. The arithmetic lives in ``app.taxes``."""

from __future__ import annotations

import uuid
from collections import defaultdict
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import today
from app.core.errors import NotFoundError, ValidationFailedError
from app.db.models import TaxEntry
from app.portfolio.tax import fy_bounds, fy_of
from app.repositories.portfolio import PortfolioRepository
from app.repositories.tax import TaxRepository
from app.repositories.users import UserRepository
from app.schemas.tax import (
    DeductionItem,
    RegimeComparison,
    RegimeOut,
    SectionStatus,
    TaxEntryIn,
    TaxExcludeIn,
    TaxProfileIn,
    TaxSaverStatus,
)
from app.taxes.deductions import (
    BankTxn,
    Detected,
    FundTxn,
    detect_bank,
    detect_elss,
    estimate_salary,
    is_savings_interest,
)
from app.taxes.income import SECTION_LABELS, SECTIONS, Profile, RegimeResult, caps, compare

INFLOW = {"purchase", "sip", "switch_in"}


def r0(value: float | Decimal) -> Decimal:
    return Decimal(round(float(value)))


def _regime(r: RegimeResult) -> RegimeOut:
    return RegimeOut(
        regime=r.regime,
        gross_income=r0(r.gross_income),
        standard_deduction=r0(r.standard_deduction),
        deductions=r0(sum(r.deductions.values())),
        taxable=r0(r.taxable),
        rebate=r0(r.rebate),
        cess=r0(r.cess),
        tax=r0(r.tax),
        marginal_rate_pct=Decimal(str(r.marginal_rate_pct)),
    )


def _item(d: Detected, source: str) -> DeductionItem:
    return DeductionItem(
        id=None,
        key=d.key,
        section=d.section,
        label=d.label,
        amount=r0(d.amount),
        on=d.on,
        source=source,
        evidence=d.evidence,
    )


class TaxSaverService:
    def __init__(self, session: AsyncSession, user_id: uuid.UUID) -> None:
        self.s = session
        self.user_id = user_id
        self.repo = TaxRepository(session)

    def _fy(self, fy: str | None) -> str:
        fy = fy or fy_of(today())
        try:
            start, _ = fy_bounds(fy)
        except ValueError as exc:
            raise ValidationFailedError(str(exc)) from exc
        if start.year < 2024:
            raise ValidationFailedError("NetFinMantra models income tax from FY 2024-25 onwards")
        return fy

    async def status(self, fy: str | None = None) -> TaxSaverStatus:
        fy = self._fy(fy)
        start, end = fy_bounds(fy)
        as_of = today()
        bank = [
            BankTxn(f"txn:{tid}", posted, float(amount), desc, cat)
            for tid, posted, amount, desc, cat in await self.repo.bank_transactions(
                self.user_id, start, end
            )
        ]
        funds = [
            FundTxn(
                f"mf:{t.id}",
                t.txn_date,
                float(t.amount),
                t.scheme.name,
                t.scheme.category,
                t.txn_type.value in INFLOW,
            )
            for t in await PortfolioRepository(self.s).transactions(self.user_id)
            if start <= t.txn_date <= end
        ]
        entries = await self.repo.entries(self.user_id, fy)
        excluded_keys = {e.source_key for e in entries if e.kind == "exclude"}

        found = [_item(d, "bank") for d in detect_bank(bank)]
        found += [_item(d, "portfolio") for d in detect_elss(funds)]
        items = [i for i in found if i.key not in excluded_keys]
        excluded = [i for i in found if i.key in excluded_keys]
        items += [
            DeductionItem(
                id=e.id,
                key=None,
                section=e.section,
                label=e.label,
                amount=r0(e.amount or 0),
                on=None,
                source="manual",
            )
            for e in entries
            if e.kind == "manual"
        ]
        items.sort(key=lambda i: (SECTIONS.index(i.section), i.on or end))

        profile_row = await self.repo.profile(self.user_id, fy)
        parents_senior = bool(profile_row and profile_row.parents_senior)
        interest = sum(t.amount for t in bank if is_savings_interest(t))
        estimate = estimate_salary(bank)
        if profile_row and profile_row.annual_salary is not None:
            salary: float | None = float(profile_row.annual_salary)
            source = "entered"
        elif estimate:
            salary, source = estimate.annual, "estimated"
        else:
            salary, source = None, "none"

        claimed: dict[str, float] = defaultdict(float)
        for i in items:
            claimed[i.section] += float(i.amount)
        claimed["80TTA"] += interest
        limit = caps(Profile(0, parents_senior=parents_senior))
        sections = [
            SectionStatus(
                section=sec,
                label=SECTION_LABELS[sec],
                claimed=r0(claimed.get(sec, 0)),
                limit=r0(limit[sec]),
                allowed=r0(min(claimed.get(sec, 0), limit[sec])),
                left=r0(max(0.0, limit[sec] - claimed.get(sec, 0))),
            )
            for sec in SECTIONS
        ]
        used_80c = min(claimed.get("80C", 0.0), limit["80C"])

        comparison = None
        if salary is not None:
            prof = Profile(salary, interest, interest, parents_senior)
            paid = {k: v for k, v in claimed.items() if k != "80TTA"}
            c = compare(fy, prof, paid)
            comparison = RegimeComparison(
                old=_regime(c.old),
                new=_regime(c.new),
                better=c.better,
                saving=r0(c.saving),
                breakeven_deductions=r0(c.breakeven_deductions)
                if c.breakeven_deductions is not None
                else None,
            )

        notes = [
            "estimate for a resident individual below 60; 4% cess included, surcharge not",
            "HRA exemption, employer NPS (80CCD(2)) and capital gains are not included",
            "EPF, home-loan principal and interest aren't visible in bank transactions: add them",
        ]
        if source == "estimated":
            notes.insert(
                0,
                "salary estimated from take-home credits; gross salary is higher, so enter it "
                "for an accurate comparison",
            )
        if start.year >= 2026:
            notes.append(f"FY {fy} uses the FY 2025-26 rules; Budget 2026 changes aren't modelled")
        return TaxSaverStatus(
            fy=fy,
            as_of=as_of,
            days_left=max(0, (end - as_of).days),
            salary=r0(salary) if salary is not None else None,
            salary_source=source,
            salary_monthly_credit=r0(estimate.monthly_average) if estimate else None,
            other_income=r0(interest),
            parents_senior=parents_senior,
            items=items,
            excluded=excluded,
            sections=sections,
            used_80c=r0(used_80c),
            left_80c=r0(limit["80C"] - used_80c),
            comparison=comparison,
            notes=notes,
        )

    async def _bump(self) -> None:
        await UserRepository(self.s).bump_data_version(self.user_id)

    async def save_profile(self, body: TaxProfileIn) -> TaxSaverStatus:
        fy = self._fy(body.fy)
        await self.repo.save_profile(self.user_id, fy, body.annual_salary, body.parents_senior)
        await self._bump()
        return await self.status(fy)

    async def add_entry(self, body: TaxEntryIn) -> DeductionItem:
        fy = self._fy(body.fy)
        e = await self.repo.add_entry(
            TaxEntry(
                user_id=self.user_id,
                fy=fy,
                kind="manual",
                section=body.section,
                label=body.label.strip(),
                amount=body.amount,
            )
        )
        await self._bump()
        return DeductionItem(
            id=e.id,
            key=None,
            section=body.section,
            label=e.label,
            amount=r0(body.amount),
            on=None,
            source="manual",
        )

    async def exclude(self, body: TaxExcludeIn) -> TaxSaverStatus:
        fy = self._fy(body.fy)
        current = await self.status(fy)
        if not any(i.key == body.key for i in current.items):
            raise NotFoundError("no detected deduction with that key this year")
        await self.repo.add_entry(
            TaxEntry(
                user_id=self.user_id, fy=fy, kind="exclude", label=body.label, source_key=body.key
            )
        )
        await self._bump()
        return await self.status(fy)

    async def delete_entry(self, entry_id: uuid.UUID) -> None:
        """Remove a manual deduction, or bring back a ruled-out one."""
        if not await self.repo.delete_entry(self.user_id, entry_id):
            raise NotFoundError("tax entry not found")
        await self._bump()

    async def restore(self, fy: str | None, key: str) -> TaxSaverStatus:
        fy = self._fy(fy)
        for e in await self.repo.entries(self.user_id, fy):
            if e.kind == "exclude" and e.source_key == key:
                await self.repo.delete_entry(self.user_id, e.id)
                await self._bump()
                return await self.status(fy)
        raise NotFoundError("that deduction isn't ruled out")
