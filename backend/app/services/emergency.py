"""Emergency fund check (ADR-0026): months of spending and EMIs that reachable money covers.

Spending is the same 6-month average the retirement planner uses (without EMIs); EMIs come from
the loans in net worth, so they are counted once. Reachable money is bank balances and FDs from
net worth plus liquid and short-term debt funds from the portfolio. Funds linked to a goal are
left out: that money is already spoken for. The rules are in ``app.emergency.fund``.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import today
from app.core.money import format_inr
from app.emergency.fund import TIER_LABELS, Source, check, default_target, is_liquid_fund
from app.repositories.finance import GoalRepository
from app.repositories.insurance import InsuranceRepository
from app.schemas.emergency import EmergencyOut, SourceOut, TierOut
from app.services.networth import NetWorthService
from app.services.portfolio import PortfolioService
from app.services.retirement import RetirementService

#: Net worth kinds left out of the emergency fund (counted in ``not_counted``).
LOCKED_KINDS = {"ppf", "epf", "nps", "stocks", "gold"}


def r0(x: float | Decimal) -> Decimal:
    return Decimal(round(float(x)))


class EmergencyService:
    def __init__(self, session: AsyncSession, user_id: uuid.UUID) -> None:
        self.s = session
        self.user_id = user_id

    async def check(self, months: int | None = None) -> EmergencyOut:
        on = today()
        notes: list[str] = []
        lines = await NetWorthService(self.s, self.user_id)._item_lines(on)
        sources: list[Source] = []
        not_counted = Decimal(0)
        emis = Decimal(0)
        for ln in lines:
            if ln.side == "liability":
                if ln.emi and ln.value > 0:
                    emis += ln.emi
                continue
            if ln.kind == "bank":
                sources.append(Source("instant", ln.name, float(ln.value)))
            elif ln.kind == "fd":
                sources.append(Source("fd", ln.name, float(ln.value)))
            elif ln.kind in LOCKED_KINDS:
                not_counted += ln.value

        goals = GoalRepository(self.s)
        goal_funds = {g.isin for g in await goals.fund_links(self.user_id)}
        linked = Decimal(0)
        for h in await PortfolioService(self.s, self.user_id).holdings():
            if h.isin in goal_funds:
                linked += h.current_value
                not_counted += h.current_value
            elif is_liquid_fund(h.asset_class, h.category, h.scheme_name):
                sources.append(Source("days", h.scheme_name.removesuffix(" (synthetic)"),
                                      float(h.current_value)))  # fmt: skip
            else:
                not_counted += h.current_value
        if linked:
            notes.append(
                f"Funds linked to a goal ({format_inr(r0(linked)).removesuffix('.00')}) are left "
                "out: that money is "
                "already set aside."
            )

        notes.extend(
            f'Your "{g.name}" goal records '
            f"{format_inr(r0(g.saved_amount)).removesuffix('.00')} saved; that money is counted "
            "where it is kept (bank, FD or funds), not a second time."
            for g in await goals.list_for_user(self.user_id)
            if "emergency" in g.name.lower() and g.saved_amount
        )
        spent = await RetirementService(self.s, self.user_id).average_expenses(on) or Decimal(0)
        need = spent + emis
        profile = await InsuranceRepository(self.s).profile(self.user_id)
        dependents = profile.dependents if profile else 0
        source: Literal["default", "dependents", "chosen"]
        if months is not None:
            target_months, source = months, "chosen"
        else:
            target_months = default_target(dependents)
            source = "dependents" if dependents else "default"
        c = check(sources, float(need), target_months)

        if not spent:
            notes.append("No spending found in the last 6 months: import bank transactions.")
        else:
            notes.append(
                "Spending is your average over the last 6 full months, without EMIs and "
                "transfers; EMIs come from the loans on your Net worth page."
            )
        if source == "dependents":
            notes.append("The target is 9 months because someone relies on your income.")
        if any(s.tier == "fd" for s in sources):
            notes.append("Breaking an FD early usually costs 0.5 to 1% of interest.")
        notes.append("Insurance premiums and yearly bills are not in the monthly figure.")

        return EmergencyOut(
            as_of=on,
            status=c.status,
            monthly_expenses=r0(spent),
            monthly_emis=r0(emis),
            monthly_need=r0(need),
            target_months=target_months,
            target_source=source,
            target=r0(c.target),
            have=r0(c.have),
            months_covered=Decimal(f"{c.months:.1f}") if c.months is not None else None,
            gap=r0(c.gap),
            surplus=r0(c.surplus),
            tiers=[
                TierOut(tier=t, label=TIER_LABELS[t], value=r0(v)) for t, v in c.by_tier.items()
            ],
            sources=[SourceOut(tier=s.tier, name=s.name, value=r0(s.value)) for s in sources],
            not_counted=r0(not_counted),
            notes=notes,
        )
