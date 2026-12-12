"""Capital gains on mutual funds and tax harvesting (ADR-0018).

Reads the same transactions as the portfolio (FIFO lots), classifies every sale and every lot
still held under the Indian rules in ``app.portfolio.tax``, and works out how much long-term
equity gain can still be booked inside this year's exemption. Pure arithmetic: it never says
whether to sell a fund, only what a sale would cost or save in tax.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import today
from app.core.errors import ValidationFailedError
from app.core.settings import get_settings
from app.db.models import MfScheme, MfTransaction
from app.portfolio.tax import (
    LotView,
    Realised,
    classify,
    compute_gains,
    fifo,
    fy_bounds,
    fy_of,
    group_by_fund,
    harvest_plan,
    lock_in_months,
    lot_views,
    ltcg_exemption,
    realised_equity_ltcg,
    tax_class,
)
from app.repositories.portfolio import PortfolioRepository
from app.schemas.portfolio import (
    CapitalGainsReport,
    HarvestPlan,
    HarvestStepOut,
    RealisedGainOut,
    TaxableBucket,
    UnrealisedFund,
)
from app.services.portfolio import PortfolioService, r0, to_txn

HARVEST_TAX_RATE = 12.5
UPCOMING_DAYS = 90


def _rate(rate_pct: float | None) -> str:
    return "slab" if rate_pct is None else f"{rate_pct:g}%"


def _cls(scheme: MfScheme) -> str:
    return tax_class(scheme.asset_class, scheme.category)


class TaxService:
    def __init__(self, session: AsyncSession, user_id: uuid.UUID) -> None:
        self.portfolio = PortfolioService(session, user_id)
        self.repo = PortfolioRepository(session)

    async def _realised(
        self,
    ) -> tuple[list[Realised], dict[str, list[MfTransaction]], dict[str, MfScheme]]:
        by_isin, schemes = await self.portfolio._load()
        rows: list[Realised] = []
        for isin, txns in by_isin.items():
            matches, _ = fifo(to_txn(t) for t in txns)
            rows.extend(classify(isin, _cls(schemes[isin]), matches))
        return rows, by_isin, schemes

    async def capital_gains(
        self, fy: str | None = None, slab_rate_pct: float | None = None
    ) -> CapitalGainsReport:
        fy = fy or fy_of(today())
        try:
            fy_bounds(fy)
        except ValueError as exc:
            raise ValidationFailedError(str(exc)) from exc
        slab = get_settings().tax_slab_rate_pct if slab_rate_pct is None else slab_rate_pct
        rows, _, schemes = await self._realised()
        result = compute_gains(rows, fy, slab)
        start, end = fy_bounds(fy)
        realised = [
            RealisedGainOut(
                isin=r.fund,
                scheme_name=schemes[r.fund].name,
                tax_class=r.cls,
                bought_on=r.bought,
                sold_on=r.sold,
                units=Decimal(str(round(r.units, 3))),
                cost=r0(r.cost),
                proceeds=r0(r.proceeds),
                gain=r0(r.gain),
                term="long" if r.long_term else "short",
                rate=_rate(r.rate_pct),
            )
            for r in sorted(rows, key=lambda r: (r.sold, r.bought or date.min))
            if start <= r.sold <= end
        ]
        taxable = [
            TaxableBucket(
                term=b.term,
                group=b.group,
                rate=_rate(b.rate_pct),
                amount=r0(b.gain),
            )
            for b in result.taxable
        ]
        years = sorted({fy_of(r.sold) for r in rows} | {fy}, reverse=True)
        return CapitalGainsReport(
            fy=fy,
            slab_rate_pct=Decimal(str(slab)),
            stcg_equity=r0(result.stcg_equity),
            ltcg_equity=r0(result.ltcg_equity),
            stcg_slab=r0(result.stcg_slab),
            ltcg_other=r0(result.ltcg_other),
            st_losses=r0(result.st_losses),
            lt_losses=r0(result.lt_losses),
            ltcg_exemption=r0(result.ltcg_exemption),
            exemption_used=r0(result.exemption_used),
            exemption_left=r0(result.ltcg_exemption - result.exemption_used),
            taxable=taxable,
            estimated_tax=r0(result.tax),
            realised=realised,
            available_years=years,
            notes=result.notes,
        )

    async def harvest(self) -> HarvestPlan:
        rows, by_isin, schemes = await self._realised()
        as_of = today()
        fy = fy_of(as_of)
        navs = await self.repo.latest_navs(by_isin)
        views = []
        for isin, txns in by_isin.items():
            latest = navs.get(isin)
            if not latest:
                continue
            _, lots = fifo(to_txn(t) for t in txns)
            scheme = schemes[isin]
            views.extend(
                lot_views(
                    scheme.name, isin, _cls(scheme), lots, float(latest[0][1]), as_of,
                    lock_in_months(scheme.category, scheme.name),
                )
            )  # fmt: skip
        by_fund = group_by_fund(views)

        exemption = ltcg_exemption(fy)
        booked = realised_equity_ltcg(rows, fy)
        room = max(0.0, exemption - booked)
        steps = harvest_plan(by_fund, room, as_of)
        total = sum(s.gain for s in steps)

        unrealised = [self._fund_view(isin, schemes[isin], lots, as_of)
                      for isin, lots in by_fund.items()]  # fmt: skip
        unrealised.sort(key=lambda u: u.value, reverse=True)

        _, fy_end = fy_bounds(fy)
        notes = [
            "selling and buying back the same fund resets the purchase date; the new units need "
            "another 12 months to be long term",
            "exit loads, stamp duty and STT are not included; check the fund's exit load first",
            "ELSS units are locked in for 3 years from each purchase and are left out until then",
            "only funds in FinPilot are counted; gains booked elsewhere this year use the same "
            "exemption",
            f"the exemption is per financial year; this one ends on {fy_end.isoformat()}",
        ]
        if not steps and room > 0:
            notes.insert(0, "no long-term equity gains to book right now")
        return HarvestPlan(
            fy=fy,
            as_of=as_of,
            ltcg_exemption=r0(exemption),
            realised_ltcg=r0(booked),
            room=r0(room),
            steps=[
                HarvestStepOut(
                    isin=s.isin,
                    scheme_name=s.fund,
                    units=Decimal(str(round(s.units, 3))),
                    amount=r0(s.amount),
                    gain=r0(s.gain),
                )
                for s in steps
            ],
            total_gain=r0(total),
            tax_avoided=r0(total * HARVEST_TAX_RATE / 100),
            unrealised=unrealised,
            notes=notes,
        )

    @staticmethod
    def _fund_view(
        isin: str, scheme: MfScheme, views: Sequence[LotView], as_of: date
    ) -> UnrealisedFund:
        locked = [v for v in views if v.locked(as_of)]
        lt = [v for v in views if v.long_term]
        st = [v for v in views if not v.long_term]
        upcoming = sorted(
            (v for v in st if v.long_term_from is not None
             and (v.long_term_from - as_of).days <= UPCOMING_DAYS),
            key=lambda v: v.bought,
        )  # fmt: skip
        nxt = upcoming[0] if upcoming else None
        return UnrealisedFund(
            isin=isin,
            scheme_name=scheme.name,
            tax_class=_cls(scheme),
            value=r0(sum(v.value for v in views)),
            lt_value=r0(sum(v.value for v in lt)),
            lt_gain=r0(sum(v.gain for v in lt)),
            st_value=r0(sum(v.value for v in st)),
            st_gain=r0(sum(v.gain for v in st)),
            locked_value=r0(sum(v.value for v in locked)),
            unlocks_on=min((v.locked_until for v in locked if v.locked_until), default=None),
            next_long_term_on=nxt.long_term_from if nxt else None,
            next_long_term_gain=r0(sum(v.gain for v in upcoming
                                       if v.long_term_from == nxt.long_term_from))
            if nxt else None,
        )  # fmt: skip
