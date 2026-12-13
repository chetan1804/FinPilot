"""Insurance check (ADR-0025): is the life and health cover enough, and what does it cost?

Inputs come from what NetFinMantra already knows: income from the Tax page (entered or estimated
from salary credits) unless the user enters it here, loans and savings from net worth and the
portfolio, and premiums seen in the bank, which are offered as policies to add.
"""

from __future__ import annotations

import re
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import today
from app.core.errors import NotFoundError
from app.db.models import InsurancePolicy, InsuranceProfile
from app.insurance.cover import Policy, health_check, life_check, yearly_premium
from app.repositories.insurance import InsuranceRepository
from app.repositories.users import UserRepository
from app.schedule.upcoming import MONTHS, add_months
from app.schemas.insurance import (
    HealthOut,
    InsuranceOut,
    LifeOut,
    PolicyIn,
    PolicyKind,
    PolicyOut,
    ProfileIn,
    Suggestion,
)
from app.services.insights import InsightsService
from app.services.networth import NetWorthService
from app.services.tax_saver import TaxSaverService
from app.taxes.deductions import BANK_RULES

#: Net worth asset kinds a family could draw on (not gold, property or "other").
SAVINGS_KINDS = {"bank", "fd", "ppf", "epf", "nps", "stocks", "mutual_funds"}
HEALTH_RULE = next(p for _, label, p in BANK_RULES if label == "Health insurance premium")
LIFE_RULE = next(p for _, label, p in BANK_RULES if label == "Life insurance premium")
INSURANCE_CATEGORY = "Insurance"
SAME_PREMIUM = Decimal("0.03")
LOOKBACK_DAYS = 400
DEFAULT = ProfileIn()


def display_name(key: str) -> str:
    """'lic premium' -> 'LIC Premium': short words are usually acronyms (LIC, SBI, AIA)."""
    return " ".join(w.upper() if len(w) <= 3 else w.capitalize() for w in key.split())


def r0(x: float | Decimal) -> Decimal:
    return Decimal(round(float(x)))


def _policy(p: InsurancePolicy) -> Policy:
    return Policy(p.kind, float(p.cover), float(p.premium), p.frequency, p.employer)  # type: ignore[arg-type]


def next_due(due: date | None, frequency: str, on: date) -> date | None:
    """The first premium date on or after ``on``: a past date rolls forward by the frequency."""
    if due is None:
        return None
    k = 0
    while (d := add_months(due, MONTHS[frequency] * k, due.day)) < on:
        k += 1
    return d


def _out(p: InsurancePolicy) -> PolicyOut:
    return PolicyOut(
        id=p.id,
        kind=p.kind,
        name=p.name,
        cover=r0(p.cover),
        premium=r0(p.premium),
        frequency=p.frequency,
        next_due=next_due(p.next_due, p.frequency, today()),
        employer=p.employer,
        yearly_premium=r0(yearly_premium(_policy(p))),
    )


class InsuranceService:
    def __init__(self, session: AsyncSession, user_id: uuid.UUID) -> None:
        self.s = session
        self.user_id = user_id
        self.repo = InsuranceRepository(session)

    async def suggestions(self, policies: list[InsurancePolicy]) -> list[Suggestion]:
        """Premiums paid from the bank in the last 13 months that match no policy's premium."""
        on = today()
        history = await InsightsService(self.s, self.user_id).history(on, LOOKBACK_DAYS)
        seen: dict[str, list[tuple[date, Decimal]]] = {}
        kinds: dict[str, PolicyKind] = {}
        for t in history:
            if t.amount >= 0:
                continue
            text = f"{t.merchant} {t.description}"
            if HEALTH_RULE.search(text):
                kind: PolicyKind = "health"
            elif LIFE_RULE.search(text) or t.category == INSURANCE_CATEGORY:
                kind = "life"
            else:
                continue
            key = t.merchant or re.sub(r"\s+\S*\d\S*", "", t.description).strip()
            seen.setdefault(key, []).append((t.posted_at, -t.amount))
            kinds[key] = kind
        premiums = [p.premium for p in policies]
        out: list[Suggestion] = []
        for key, paid in seen.items():
            last, amount = max(paid)
            if any(abs(amount - p) <= p * SAME_PREMIUM for p in premiums):
                continue
            out.append(
                Suggestion(
                    kind=kinds[key],
                    name=display_name(key),
                    premium=r0(amount),
                    last_paid=last,
                    times=len(paid),
                )
            )
        return sorted(out, key=lambda x: -x.premium)

    async def check(self) -> InsuranceOut:
        on = today()
        row = await self.repo.profile(self.user_id)
        profile = (
            ProfileIn(
                annual_income=r0(row.annual_income) if row.annual_income is not None else None,
                dependents=row.dependents,
                income_multiple=row.income_multiple,
                health_target=r0(row.health_target),
            )
            if row
            else None
        )
        p = profile or DEFAULT
        notes: list[str] = []
        income: Decimal | None
        if p.annual_income is not None:
            income, source = p.annual_income, "entered"
        else:
            tax = await TaxSaverService(self.s, self.user_id).status()
            income = tax.salary
            source = {"entered": "tax_profile", "estimated": "estimated"}.get(
                tax.salary_source, "none"
            )
            if source == "estimated":
                notes.append("Income is estimated from salary credits; enter it for accuracy.")

        lines, _, _ = await NetWorthService(self.s, self.user_id)._lines(on)
        loans = sum((ln.value for ln in lines if ln.side == "liability"), Decimal(0))
        savings = sum(
            (ln.value for ln in lines if ln.side == "asset" and ln.kind in SAVINGS_KINDS),
            Decimal(0),
        )
        rows = await self.repo.policies(self.user_id)
        policies = [_policy(x) for x in rows]
        life = life_check(
            policies,
            float(income) if income is not None else None,
            p.income_multiple,
            float(loans),
            float(savings),
            p.dependents,
        )
        health = health_check(policies, float(p.health_target))
        yearly = r0(sum((yearly_premium(x) for x in policies), 0.0))
        if profile is None:
            notes.append(
                "Using defaults: no dependents, 10 years of income, ₹10 lakh health cover. "
                "Set your own on the Insurance page."
            )
        if any(x.kind == "life" for x in policies):
            notes.append(
                "Other life policies count at their sum assured; endowment and ULIP plans often "
                "cover far less than they cost."
            )
        if health.status == "employer_only":
            notes.append("Health cover through your job ends when you leave it.")
        return InsuranceOut(
            as_of=on,
            profile=profile,
            income=r0(income) if income is not None else None,
            income_source=source,
            policies=[_out(x) for x in rows],
            life=LifeOut(
                status=life.status,
                need=r0(life.need),
                income_part=r0(life.income_part),
                loans=r0(life.loans),
                savings=r0(life.savings),
                have=r0(life.have),
                gap=r0(life.gap),
                share_pct=Decimal(f"{life.share * 100:.1f}") if life.share is not None else None,
            ),
            health=HealthOut(
                status=health.status,
                target=r0(health.target),
                personal=r0(health.personal),
                employer=r0(health.employer),
                gap=r0(health.gap),
            ),
            yearly_premiums=yearly,
            premiums_pct_income=(
                Decimal(f"{float(yearly) / float(income) * 100:.1f}") if income else None
            ),
            suggestions=await self.suggestions(rows),
            notes=notes,
        )

    async def save_profile(self, body: ProfileIn) -> InsuranceOut:
        row = await self.repo.profile(self.user_id)
        if row is None:
            row = await self.repo.add_profile(InsuranceProfile(user_id=self.user_id))
        row.annual_income = body.annual_income
        row.dependents = body.dependents
        row.income_multiple = body.income_multiple
        row.health_target = body.health_target
        await self.s.flush()
        await UserRepository(self.s).bump_data_version(self.user_id)
        return await self.check()

    async def add(self, body: PolicyIn) -> PolicyOut:
        policy = await self.repo.add(InsurancePolicy(user_id=self.user_id, **body.model_dump()))
        await UserRepository(self.s).bump_data_version(self.user_id)
        return _out(policy)

    async def update(self, policy_id: uuid.UUID, body: PolicyIn) -> PolicyOut:
        policy = await self.repo.get(self.user_id, policy_id)
        if policy is None:
            raise NotFoundError("policy not found")
        for k, v in body.model_dump().items():
            setattr(policy, k, v)
        await self.s.flush()
        await UserRepository(self.s).bump_data_version(self.user_id)
        return _out(policy)

    async def delete(self, policy_id: uuid.UUID) -> None:
        if not await self.repo.delete(self.user_id, policy_id):
            raise NotFoundError("policy not found")
        await UserRepository(self.s).bump_data_version(self.user_id)
