"""Retirement planner (ADR-0023).

The corpus a retirement needs comes from today's living costs grown with inflation. What
counts toward it:
- EPF, PPF and NPS from net worth, each growing at its own rate;
- the funds the user marks for retirement (not ones already linked to a goal);
- active SIPs into those funds, plus a monthly contribution (EPF/NPS).

The maths is in ``app.sim.retirement``. Every figure is an illustration, not a forecast.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import today
from app.core.errors import ValidationFailedError
from app.db.models import RetirementPlan
from app.repositories.finance import GoalRepository
from app.repositories.retirement import RetirementRepository
from app.repositories.users import UserRepository
from app.schemas.retirement import (
    AgeOption,
    RetirementPlanIn,
    RetirementSource,
    RetirementStatusOut,
)
from app.services.analytics import AnalyticsService, add_months
from app.services.networth import NetWorthService
from app.services.portfolio import PortfolioService
from app.sim.retirement import Asset, RetirementInputs, plan
from app.sim.retirement import RetirementPlan as Projection

RETIREMENT_KINDS = {"epf": "EPF", "ppf": "PPF", "nps": "NPS"}
EXCLUDED_SPENDING = {"EMI & Loans"}  # loans are expected to be paid off by retirement
SPENDING_MONTHS = 6
DISCLAIMER = (
    "An illustration under the stated inflation and returns, not a forecast or a "
    "recommendation. Returns are not guaranteed; taxes and costs are not modelled."
)


def r0(x: float | Decimal) -> Decimal:
    return Decimal(round(float(x)))


class RetirementService:
    def __init__(self, session: AsyncSession, user_id: uuid.UUID) -> None:
        self.s = session
        self.user_id = user_id
        self.repo = RetirementRepository(session)

    async def average_expenses(self, on: date) -> Decimal | None:
        """Average monthly spending over the last full months, without EMIs and transfers."""
        end = on.replace(day=1)
        start = add_months(end, -SPENDING_MONTHS)
        summary = await AnalyticsService(self.s, self.user_id).spending_summary(
            start, date.fromordinal(end.toordinal() - 1), "category", "debit", top_n=100
        )
        total = sum((g.total for g in summary.groups if g.key not in EXCLUDED_SPENDING), Decimal(0))
        return r0(total / SPENDING_MONTHS) if total else None

    async def _sources(self, isins: list[str], on: date) -> tuple[list[RetirementSource], Decimal]:
        lines = await NetWorthService(self.s, self.user_id)._item_lines(on)
        sources = [
            RetirementSource(
                kind=ln.kind,
                name=ln.name,
                value=r0(ln.value),
                rate_pct=ln.rate_pct if ln.kind != "nps" and ln.rate_pct else Decimal(-1),
            )
            for ln in lines
            if ln.side == "asset" and ln.kind in RETIREMENT_KINDS
        ]
        held = {h.isin: h for h in await PortfolioService(self.s, self.user_id).holdings()}
        goal_funds = {link.isin for link in await GoalRepository(self.s).fund_links(self.user_id)}
        sip = Decimal(0)
        for isin in isins:
            h = held.get(isin)
            if h is None or isin in goal_funds:
                continue
            sources.append(
                RetirementSource(
                    kind="fund", name=h.scheme_name, value=r0(h.current_value), rate_pct=Decimal(-1)
                )
            )
            if h.sip is not None and h.sip.active:
                sip += r0(h.sip.amount)
        return sources, sip

    async def status(
        self, retire_age: int | None = None, monthly_expenses: Decimal | None = None
    ) -> RetirementStatusOut:
        """The saved plan, optionally with a different retirement age or expenses (not saved)."""
        on = today()
        row = await self.repo.get(self.user_id)
        if row is None:
            return RetirementStatusOut(
                as_of=on, status="not_set_up", age=None, retire_age=None, life_expectancy=None,
                years_to_retire=None, monthly_expenses=await self.average_expenses(on),
                expenses_source="spending", expenses_at_retirement=None, corpus_needed=None,
                corpus_today=Decimal(0), corpus_future=None, monthly_sip=Decimal(0),
                projected=None, required_sip=None, extra_sip=None, progress_pct=None,
                lasts_until_age=None, inflation_pct=None, pre_return_pct=None,
                post_return_pct=None, step_up_pct=None, sources=[], options=[], plan=None,
                notes=["No retirement plan yet: add your birth year to start.", DISCLAIMER],
            )  # fmt: skip
        stored = RetirementPlanIn(
            birth_year=row.birth_year, retire_age=row.retire_age,
            life_expectancy=row.life_expectancy, monthly_expenses=row.monthly_expenses,
            inflation_pct=row.inflation_pct, pre_return_pct=row.pre_return_pct,
            post_return_pct=row.post_return_pct, step_up_pct=row.step_up_pct,
            monthly_contribution=row.monthly_contribution, isins=list(row.isins),
        )  # fmt: skip
        age = on.year - row.birth_year
        retire = retire_age or row.retire_age
        if retire >= row.life_expectancy:
            raise ValidationFailedError("retire_age must be below life expectancy")
        notes = [DISCLAIMER]
        source: Literal["entered", "spending", "none"] = "entered"
        if monthly_expenses is not None:
            expenses = monthly_expenses
        elif row.monthly_expenses is not None:
            expenses = row.monthly_expenses
        else:
            spent = await self.average_expenses(on)
            expenses = spent or Decimal(0)
            source = "spending" if spent else "none"
            if spent:
                notes.append(
                    f"Living costs are your average monthly spending over the last "
                    f"{SPENDING_MONTHS} months, without EMIs and transfers."
                )
            else:
                notes.append("No spending found: enter your monthly living costs.")
        sources, sip = await self._sources(list(row.isins), on)
        pre = float(row.pre_return_pct)
        sources = [
            s.model_copy(update={"rate_pct": row.pre_return_pct}) if s.rate_pct < 0 else s
            for s in sources
        ]
        monthly = sip + row.monthly_contribution

        def run(at: int) -> tuple[AgeOption, Projection]:
            p = plan(
                RetirementInputs(
                    age=age, retire_age=at, life_expectancy=row.life_expectancy,
                    monthly_expenses=float(expenses), inflation_pct=float(row.inflation_pct),
                    pre_return_pct=pre, post_return_pct=float(row.post_return_pct),
                    step_up_pct=float(row.step_up_pct), monthly_sip=float(monthly),
                    assets=tuple(Asset(float(s.value), float(s.rate_pct)) for s in sources),
                )
            )  # fmt: skip
            opt = AgeOption(
                retire_age=at, corpus_needed=r0(p.corpus_needed), projected=r0(p.projected),
                required_sip=r0(p.required_sip), status=p.status,
            )  # fmt: skip
            return opt, p

        _, p = run(retire)
        options = [
            run(a)[0]
            for a in (retire - 5, retire, retire + 5)
            if age < a < row.life_expectancy and 30 <= a <= 80
        ]
        return RetirementStatusOut(
            as_of=on, status=p.status, age=age, retire_age=retire,
            life_expectancy=row.life_expectancy, years_to_retire=p.months_to_retire // 12,
            monthly_expenses=r0(expenses), expenses_source=source,
            expenses_at_retirement=r0(p.expenses_at_retirement),
            corpus_needed=r0(p.corpus_needed), corpus_today=r0(p.corpus_today),
            corpus_future=r0(p.corpus_future), monthly_sip=monthly, projected=r0(p.projected),
            required_sip=r0(p.required_sip), extra_sip=r0(p.extra_sip),
            progress_pct=Decimal(str(round(p.progress_pct, 1))),
            lasts_until_age=(
                None if p.lasts_until_age is None else Decimal(str(round(p.lasts_until_age, 1)))
            ),
            inflation_pct=row.inflation_pct, pre_return_pct=row.pre_return_pct,
            post_return_pct=row.post_return_pct, step_up_pct=row.step_up_pct, sources=sources,
            options=options, plan=stored, notes=notes,
        )  # fmt: skip

    async def save(self, body: RetirementPlanIn) -> RetirementStatusOut:
        on = today()
        if body.retire_age <= on.year - body.birth_year:
            raise ValidationFailedError("retire_age must be above your current age")
        isins = sorted({i.strip().upper() for i in body.isins})
        held = {h.isin for h in await PortfolioService(self.s, self.user_id).holdings()}
        goal_funds = {link.isin for link in await GoalRepository(self.s).fund_links(self.user_id)}
        if missing := [i for i in isins if i not in held]:
            raise ValidationFailedError(f"not a fund you hold: {', '.join(missing)}")
        if taken := [i for i in isins if i in goal_funds]:
            raise ValidationFailedError(f"already set aside for a goal: {', '.join(taken)}")
        row = await self.repo.get(self.user_id) or await self.repo.add(
            RetirementPlan(user_id=self.user_id, birth_year=body.birth_year)
        )
        row.birth_year = body.birth_year
        row.retire_age = body.retire_age
        row.life_expectancy = body.life_expectancy
        row.monthly_expenses = body.monthly_expenses
        row.inflation_pct = body.inflation_pct
        row.pre_return_pct = body.pre_return_pct
        row.post_return_pct = body.post_return_pct
        row.step_up_pct = body.step_up_pct
        row.monthly_contribution = body.monthly_contribution
        row.isins = isins
        await self.s.flush()
        await UserRepository(self.s).bump_data_version(self.user_id)
        return await self.status()
