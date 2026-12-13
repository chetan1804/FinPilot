"""Family view (ADR-0026): a combined picture of the money of people who share with you.

A user shares a read-only summary with another NetFinMantra user by email; either of them can
remove the share. The viewer's own session (under their RLS context) lists the shares that
point at them. Each sharer's summary is then read in a separate session under the sharer's
own context, so the data tables keep their owner-only policies and nothing but the summary
figures leaves that session.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import today
from app.core.errors import ConflictError, NotFoundError, ValidationFailedError
from app.db.models import FamilyShare
from app.db.session import Database
from app.repositories.family import FamilyRepository
from app.repositories.users import UserRepository
from app.schemas.family import FamilyOut, FamilyTotals, MemberSummary, ShareOut
from app.services.emergency import EmergencyService
from app.services.networth import NetWorthService
from app.services.portfolio import PortfolioService

NO_ACCOUNT = "no NetFinMantra account uses that email"


async def member_summary(
    s: AsyncSession, user_id: uuid.UUID, name: str, on: date, *, is_me: bool,
    share_id: uuid.UUID | None = None,
) -> MemberSummary:  # fmt: skip
    """The figures one person's family members may see, read under that person's context."""
    lines, _, _ = await NetWorthService(s, user_id)._lines(on)
    assets = sum((ln.value for ln in lines if ln.side == "asset"), Decimal(0))
    liabilities = sum((ln.value for ln in lines if ln.side == "liability"), Decimal(0))
    emis = sum(
        (ln.emi or Decimal(0) for ln in lines if ln.side == "liability" and ln.value > 0),
        Decimal(0),
    )
    funds = await PortfolioService(s, user_id).summary()
    emergency = await EmergencyService(s, user_id).check()
    return MemberSummary(
        name=name,
        is_me=is_me,
        share_id=share_id,
        net_worth=assets - liabilities,
        assets=assets,
        liabilities=liabilities,
        funds_value=funds.current_value,
        funds_invested=funds.invested,
        funds_gain=funds.unrealised_gain,
        xirr_pct=funds.xirr_pct,
        monthly_emis=emis,
        emergency_months=emergency.months_covered,
        emergency_status=emergency.status,
    )


class FamilyService:
    def __init__(self, db: Database, session: AsyncSession, user_id: uuid.UUID) -> None:
        self.db = db
        self.s = session
        self.user_id = user_id
        self.repo = FamilyRepository(session)

    async def overview(self) -> FamilyOut:
        on = today()
        me = await UserRepository(self.s).get(self.user_id)
        if me is None:
            raise NotFoundError("user not found")
        shared_with_me: list[ShareOut] = []
        i_share_with: list[ShareOut] = []
        owners: list[tuple[uuid.UUID, uuid.UUID, str]] = []
        for share, owner, viewer in await self.repo.shares(self.user_id):
            if share.viewer_id == self.user_id:
                shared_with_me.append(_out(share.id, owner.display_name, owner.email, share))
                owners.append((owner.id, share.id, owner.display_name))
            else:
                i_share_with.append(_out(share.id, viewer.display_name, viewer.email, share))

        members = [await member_summary(self.s, self.user_id, me.display_name, on, is_me=True)]
        for owner_id, share_id, name in owners:
            # The sharer's own RLS context: the same rows they would see themselves.
            async with self.db.session(owner_id) as s:
                members.append(
                    await member_summary(s, owner_id, name, on, is_me=False, share_id=share_id)
                )

        def total(attr: str) -> Decimal:
            return sum((getattr(m, attr) for m in members), Decimal(0))

        notes = []
        if not shared_with_me:
            notes.append(
                "No one shares with you yet. A family member can share from their own Family "
                "page using your email."
            )
        notes.append(
            "Family members see totals only: net worth, funds, EMIs and emergency months, never "
            "transactions, holdings or chats."
        )
        return FamilyOut(
            as_of=on,
            members=members,
            combined=FamilyTotals(
                net_worth=total("net_worth"),
                assets=total("assets"),
                liabilities=total("liabilities"),
                funds_value=total("funds_value"),
                monthly_emis=total("monthly_emis"),
            ),
            shared_with_me=shared_with_me,
            i_share_with=i_share_with,
            notes=notes,
        )

    async def share(self, email: str) -> FamilyOut:
        viewer = await UserRepository(self.s).by_email(email)
        if viewer is None:
            raise NotFoundError(NO_ACCOUNT)
        if viewer.id == self.user_id:
            raise ValidationFailedError("you can't share with yourself")
        if await self.repo.exists(self.user_id, viewer.id):
            raise ConflictError("you already share with this person")
        await self.repo.add(self.user_id, viewer.id)
        return await self.overview()

    async def remove(self, share_id: uuid.UUID) -> FamilyOut:
        if await self.repo.delete(self.user_id, share_id) is None:
            raise NotFoundError("share not found")
        return await self.overview()


def _out(share_id: uuid.UUID, name: str, email: str, share: FamilyShare) -> ShareOut:
    return ShareOut(id=share_id, name=name, email=email, since=share.created_at.date())
