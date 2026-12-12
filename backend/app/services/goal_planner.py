"""Goal planner (ADR-0022): what each savings goal needs every month, and whether the money set
aside for it gets there.

A goal's corpus is its saved amount plus the value of the funds linked to it; its monthly SIP is
the active SIPs into those funds. The maths is in ``app.sim.goals`` and uses the goal's own
assumptions (return, inflation, step-up). Every figure is an illustration, not a forecast.
"""

from __future__ import annotations

import calendar
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import today
from app.core.errors import NotFoundError, ValidationFailedError
from app.core.money import q
from app.db.models import Goal
from app.repositories.finance import GoalRepository
from app.repositories.users import UserRepository
from app.schemas.goal_plan import (
    GoalPlanIn,
    GoalPlanner,
    GoalPlanOut,
    LinkedFund,
    SipCalcIn,
    SipCalcOut,
    UnlinkedSip,
)
from app.schemas.portfolio import HoldingOut
from app.services.portfolio import PortfolioService
from app.sim.goals import GoalInputs, inflate, months_until, plan, required_sip

DISCLAIMER = (
    "An illustration under the stated return, inflation and step-up, not a forecast or a "
    "recommendation. Returns are not guaranteed; taxes and costs are not modelled."
)


def r0(x: float | Decimal) -> Decimal:
    return Decimal(round(float(x)))


def d1(x: float) -> Decimal:
    return Decimal(str(round(x, 1)))


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def sip_schedule(first: float, months: int, step_up_pct: float) -> tuple[float, float]:
    """(total paid, last instalment) for a SIP raised every 12 months."""
    total, instalment = 0.0, first
    for k in range(months):
        if k and k % 12 == 0:
            instalment *= 1 + step_up_pct / 100
        total += instalment
    return total, instalment


def calculate(args: SipCalcIn, on: date) -> SipCalcOut:
    """Required SIP for an amount by a date, with no goal saved (the chat calculator)."""
    if args.target_date is not None:
        months = months_until(on, args.target_date)
    else:
        months = (args.years or 0) * 12
    if months < 1:
        raise ValidationFailedError("the target date must be at least a month away")
    ret, inf, step = (
        float(args.expected_return_pct),
        float(args.inflation_pct),
        float(args.step_up_pct),
    )
    savings = float(args.current_savings)
    target = inflate(float(args.target_amount), inf, months)
    need = required_sip(target, savings, ret, months, step)
    total, last = sip_schedule(need, months, step)
    return SipCalcOut(
        months=months,
        target_today=r0(args.target_amount),
        target_future=r0(target),
        current_savings=r0(savings),
        required_sip=r0(need),
        required_sip_no_step_up=r0(required_sip(target, savings, ret, months, 0.0)),
        last_year_sip=r0(last),
        total_invested=r0(savings + total),
        inflation_pct=args.inflation_pct,
        expected_return_pct=args.expected_return_pct,
        step_up_pct=args.step_up_pct,
        disclaimer=DISCLAIMER,
    )


class GoalPlannerService:
    def __init__(self, session: AsyncSession, user_id: uuid.UUID) -> None:
        self.s = session
        self.user_id = user_id
        self.goals = GoalRepository(session)

    async def _holdings(self) -> dict[str, HoldingOut]:
        held = await PortfolioService(self.s, self.user_id).holdings()
        return {h.isin: h for h in held}

    def _plan(
        self, goal: Goal, isins: list[str], held: dict[str, HoldingOut], on: date
    ) -> GoalPlanOut:
        funds = [
            LinkedFund(
                isin=i,
                scheme_name=held[i].scheme_name,
                value=r0(held[i].current_value),
                monthly_sip=r0(sip.amount) if (sip := held[i].sip) and sip.active else Decimal(0),
            )
            for i in isins
            if i in held
        ]
        funds_value = sum((f.value for f in funds), Decimal(0))
        monthly = sum((f.monthly_sip for f in funds), Decimal(0))
        corpus = q(goal.saved_amount) + funds_value
        p = plan(
            GoalInputs(
                target_today=float(goal.target_amount),
                target_date=goal.target_date,
                corpus=float(corpus),
                monthly_sip=float(monthly),
                return_pct=float(goal.expected_return_pct),
                inflation_pct=float(goal.inflation_pct),
                step_up_pct=float(goal.step_up_pct),
            ),
            on,
        )
        finite = p.required_sip != float("inf")
        dated = goal.target_date is not None
        return GoalPlanOut(
            id=goal.id,
            name=goal.name,
            target_amount=r0(goal.target_amount),
            target_date=goal.target_date,
            saved_amount=r0(goal.saved_amount),
            funds_value=funds_value,
            corpus=r0(corpus),
            monthly_sip=monthly,
            inflation_pct=goal.inflation_pct,
            expected_return_pct=goal.expected_return_pct,
            step_up_pct=goal.step_up_pct,
            months_left=p.months,
            target_future=r0(p.target_future),
            projected=r0(p.projected),
            required_sip=r0(p.required_sip) if dated and finite else None,
            extra_sip=r0(p.extra_sip) if dated and finite else None,
            progress_pct=d1(p.progress_pct),
            funded_pct=d1(min(p.funded_pct, 999.0)),
            status=p.status,
            reach_date=(
                add_months(on, p.months_to_reach)
                if p.months_to_reach is not None and monthly > 0
                else None
            ),
            linked_funds=funds,
        )

    async def overview(self) -> GoalPlanner:
        on = today()
        goals = await self.goals.list_for_user(self.user_id)
        links = await self.goals.fund_links(self.user_id)
        held = await self._holdings()
        by_goal: dict[uuid.UUID, list[str]] = {}
        for link in links:
            by_goal.setdefault(link.goal_id, []).append(link.isin)
        plans = [self._plan(g, sorted(by_goal.get(g.id, [])), held, on) for g in goals]
        linked = {link.isin for link in links}
        unlinked = [
            UnlinkedSip(isin=h.isin, scheme_name=h.scheme_name, amount=r0(h.sip.amount))
            for h in held.values()
            if h.isin not in linked and h.sip is not None and h.sip.active
        ]
        unlinked_value = sum(
            (r0(h.current_value) for h in held.values() if h.isin not in linked), Decimal(0)
        )
        required = sum((p.required_sip or Decimal(0) for p in plans), Decimal(0))
        current = sum((p.monthly_sip for p in plans if p.target_date), Decimal(0))
        extra = sum((p.extra_sip or Decimal(0) for p in plans), Decimal(0))
        notes = [DISCLAIMER]
        if unlinked:
            total = sum((u.amount for u in unlinked), Decimal(0))
            notes.append(
                f"{len(unlinked)} active SIP(s) of ₹{total:,} a month are not linked to a goal."
            )
        if any(p.status == "no_date" for p in plans):
            notes.append("Goals without a target date have no required SIP; add a date to plan.")
        return GoalPlanner(
            as_of=on,
            goals=plans,
            total_required_sip=required,
            total_current_sip=current,
            total_extra_sip=extra,
            unlinked_sips=unlinked,
            unlinked_value=unlinked_value,
            notes=notes,
        )

    async def update(self, goal_id: uuid.UUID, body: GoalPlanIn) -> GoalPlanOut:
        goal = await self.goals.get(self.user_id, goal_id)
        if goal is None:
            raise NotFoundError("goal not found")
        fields = body.model_fields_set
        held = await self._holdings()
        if body.target_amount is not None:
            goal.target_amount = q(body.target_amount)
        if "target_date" in fields:
            goal.target_date = body.target_date
        if body.saved_amount is not None:
            goal.saved_amount = q(body.saved_amount)
        if body.inflation_pct is not None:
            goal.inflation_pct = body.inflation_pct
        if body.expected_return_pct is not None:
            goal.expected_return_pct = body.expected_return_pct
        if body.step_up_pct is not None:
            goal.step_up_pct = body.step_up_pct
        if body.isins is not None:
            isins = sorted({i.strip().upper() for i in body.isins})
            missing = [i for i in isins if i not in held]
            if missing:
                raise ValidationFailedError(f"not a fund you hold: {', '.join(missing)}")
            await self.goals.set_funds(self.user_id, goal.id, isins)
        await self.s.flush()
        await UserRepository(self.s).bump_data_version(self.user_id)
        links = await self.goals.fund_links(self.user_id)
        mine = sorted(link.isin for link in links if link.goal_id == goal.id)
        return self._plan(goal, mine, held, today())
