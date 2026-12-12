"""Upcoming payments (ADR-0024): everything due in the next weeks, in one list.

Sources:
- recurring debits found in bank transactions (bills, subscriptions, EMIs);
- active SIPs detected in the portfolio;
- loan EMIs entered in net worth (with an EMI day);
- insurance premiums with a due date (ADR-0025);
- income tax dates.

A SIP shows once, per fund. The bank debit that pays a SIP is dropped when SIPs are known. An
EMI entered in net worth is dropped when the same EMI is already seen in the bank.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import today
from app.core.money import format_inr
from app.db.models import Transaction
from app.repositories.insurance import InsuranceRepository
from app.schedule.upcoming import Kind, Series, next_on_day, schedule, tax_dates
from app.schemas.upcoming import DueOut, KindTotal, UpcomingOut, WeekTotal
from app.services.insights import InsightsService
from app.services.networth import NetWorthService
from app.services.portfolio import PortfolioService
from app.services.tax_saver import TaxSaverService

LABELS: dict[Kind, str] = {
    "sip": "SIPs",
    "emi": "Loan EMIs",
    "bill": "Bills and rent",
    "subscription": "Subscriptions",
    "insurance": "Insurance premiums",
    "tax": "Tax dates",
}
INVESTMENTS = "Investments"
EMI_CATEGORY = "EMI & Loans"
SAME_AMOUNT = Decimal("0.03")


def r0(x: float | Decimal) -> Decimal:
    return Decimal(round(float(x)))


class UpcomingService:
    def __init__(self, session: AsyncSession, user_id: uuid.UUID) -> None:
        self.s = session
        self.user_id = user_id

    async def data_through(self) -> date | None:
        stmt = select(func.max(Transaction.posted_at)).where(Transaction.user_id == self.user_id)
        return await self.s.scalar(stmt)

    async def series(self, on: date) -> tuple[list[Series], list[str]]:
        notes: list[str] = []
        portfolio = await PortfolioService(self.s, self.user_id).summary()
        sips = [x for x in portfolio.sips if x.active]
        found: list[Series] = [
            Series(
                kind="sip",
                name=x.scheme_name.replace(" (synthetic)", ""),
                amount=float(x.amount),
                cadence="monthly",
                next_date=next_on_day(x.day_of_month, x.last),
                source="portfolio",
            )
            for x in sips
        ]
        report = await InsightsService(self.s, self.user_id).subscriptions(on)
        bank_emis: list[Decimal] = []
        recurring = [(x, True) for x in report.subscriptions] + [
            (x, False) for x in report.recurring_bills_not_subscriptions
        ]
        for sub, is_subscription in recurring:
            if sub.category == INVESTMENTS and sips:
                notes.append(
                    f"The {sub.merchant.title()} bank debit is shown per fund, as SIPs, not twice."
                )
                continue
            kind: Kind = "subscription" if is_subscription else "bill"
            if sub.category == EMI_CATEGORY:
                kind = "emi"
                bank_emis.append(sub.amount)
            elif sub.category == "Insurance":
                kind = "insurance"
            found.append(
                Series(
                    kind=kind,
                    name=sub.merchant.title(),
                    amount=float(sub.amount),
                    cadence=sub.cadence,
                    next_date=sub.next_expected,
                    source="bank",
                )
            )
        lines = await NetWorthService(self.s, self.user_id)._item_lines(on)
        for ln in lines:
            if ln.side != "liability" or not ln.emi or not ln.months_left:
                continue
            if any(abs(e - ln.emi) <= ln.emi * SAME_AMOUNT for e in bank_emis):
                continue  # already seen as a bank debit
            if ln.emi_day is None:
                notes.append(f"Add the EMI day to {ln.name} in net worth to see its dates.")
                continue
            found.append(
                Series(
                    kind="emi",
                    name=ln.name,
                    amount=float(ln.emi),
                    cadence="monthly",
                    next_date=next_on_day(ln.emi_day, on - timedelta(days=1)),
                    source="net worth",
                    remaining=ln.months_left,
                    from_data=False,
                )
            )
        # a premium already seen as a recurring insurance debit in the bank isn't added twice
        bank = [s.amount for s in found if s.kind == "insurance" and s.amount]
        for policy in await InsuranceRepository(self.s).policies(self.user_id):
            premium = float(policy.premium)
            if not premium or policy.next_due is None:
                continue
            if any(abs(b - premium) <= premium * float(SAME_AMOUNT) for b in bank):
                continue
            found.append(
                Series(
                    kind="insurance",
                    name=policy.name,
                    amount=premium,
                    cadence=policy.frequency,
                    next_date=policy.next_due,
                    source="insurance",
                    from_data=False,
                )
            )
        return found, notes

    async def upcoming(self, days: int = 30) -> UpcomingOut:
        on = today()
        end = on + timedelta(days=days)
        through = await self.data_through()
        series, notes = await self.series(on)
        items = [
            DueOut(
                date=d.on,
                kind=d.kind,
                name=d.name,
                amount=r0(d.amount) if d.amount is not None else None,
                source=d.source,
                status=d.status,
            )
            for d in schedule(series, on, end, through)
        ]
        left_80c: Decimal | None = None
        for d, name, what in tax_dates(on, end):
            amount = None
            if name.startswith("Last day for 80C"):
                if left_80c is None:
                    left_80c = (await TaxSaverService(self.s, self.user_id).status()).left_80c
                if left_80c:
                    room = format_inr(r0(left_80c)).removesuffix(".00")
                    what = f"{what}; {room} of 80C room left"
            items.append(
                DueOut(
                    date=d,
                    kind="tax",
                    name=name,
                    amount=amount,
                    source="tax calendar",
                    status="upcoming",
                    detail=what,
                )
            )
        items.sort(key=lambda x: (x.date, x.kind == "tax", -(x.amount or 0)))
        upcoming = [i for i in items if i.status == "upcoming" and i.amount is not None]
        due_window = sum((i.amount or Decimal(0) for i in upcoming), Decimal(0))
        due_7d = sum(
            (i.amount or Decimal(0) for i in upcoming if i.date <= on + timedelta(days=7)),
            Decimal(0),
        )
        not_imported = sum(
            (i.amount or Decimal(0) for i in items if i.status == "not_imported"), Decimal(0)
        )
        by_kind: dict[Kind, list[Decimal]] = {}
        for i in upcoming:
            by_kind.setdefault(i.kind, []).append(i.amount or Decimal(0))
        weeks: list[WeekTotal] = []
        for w in range((days + 6) // 7):
            start = on + timedelta(days=7 * w)
            span = [i for i in upcoming if start <= i.date < start + timedelta(days=7)]
            total = sum((i.amount or Decimal(0) for i in span), Decimal(0))
            weeks.append(WeekTotal(start=start, total=total, count=len(span)))
        lines = await NetWorthService(self.s, self.user_id)._item_lines(on)
        banks = [ln.value for ln in lines if ln.side == "asset" and ln.kind == "bank"]
        balance = sum(banks, Decimal(0)) if banks else None
        after = balance - due_window if balance is not None else None
        low = balance is not None and balance < due_7d
        if through and through < on:
            notes.append(
                f"Transactions are imported up to {through:%d %b %Y}; payments expected after "
                "that are marked 'not imported yet', not missed."
            )
        if balance is not None:
            notes.append("Income such as salary isn't counted in the balance check.")
        kinds = [
            KindTotal(kind=k, label=LABELS[k], total=sum(v, Decimal(0)), count=len(v))
            for k, v in by_kind.items()
        ]
        return UpcomingOut(
            as_of=on,
            days=days,
            data_through=through,
            items=items,
            due_7d=due_7d,
            due_window=due_window,
            not_imported_total=not_imported,
            by_kind=sorted(kinds, key=lambda k: -k.total),
            weeks=weeks,
            bank_balance=balance,
            after_window=after,
            low_balance=low,
            notes=list(dict.fromkeys(notes)),
        )
