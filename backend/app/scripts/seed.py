"""Seed two demo users with 12 months of synthetic transactions and a synthetic mutual fund
portfolio (three years of SIPs and NAVs).

    python -m app.scripts.seed [--if-empty] [--reset] [--end 2026-11-30]

Runs through the normal service layer as the RLS-subject app role. Seeded history is
pre-labelled (as if the user had categorised it), with `category_source = user`.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import uuid
from datetime import date

from sqlalchemy import delete, func, select

from app.core.clock import today
from app.core.logging import configure_logging, get_logger
from app.core.settings import get_settings
from app.core.text import normalize_merchant
from app.db.models import CategorySource, MfSource, MfTransaction, TaxEntry, TxnSource, User
from app.db.reference import system_category_id
from app.db.session import Database
from app.ingest.mf import MfRecord, ParsedStatement
from app.portfolio.tax import fy_of
from app.repositories.finance import TransactionRepository
from app.repositories.portfolio import PortfolioRepository
from app.repositories.users import UserRepository
from app.schemas.finance import AccountCreate
from app.scripts.synthetic import (
    DEMO_PASSWORD,
    MF_AMC,
    MF_SCHEMES,
    PERSONAS,
    Persona,
    default_end,
    generate,
    mf_nav_history,
    mf_transactions,
)
from app.services.auth import AuthService
from app.services.finance import FinanceService
from app.services.portfolio import PortfolioService

log = get_logger(__name__)


async def seed_persona(db: Database, persona: Persona, end: date) -> int:
    settings = get_settings()
    async with db.session() as s:
        user = await AuthService(s, settings).register(
            persona.email, DEMO_PASSWORD, persona.display_name
        )
        if persona.key == "asha":
            user.is_admin = True
        user_id = user.id
    async with db.session(user_id) as s:
        svc = FinanceService(s, user_id)
        savings = await svc.create_account(
            AccountCreate(name="HDFC Savings", institution="HDFC Bank", account_type="savings")
        )
        card = await svc.create_account(
            AccountCreate(
                name="ICICI Credit Card", institution="ICICI Bank", account_type="credit_card"
            )
        )
        rows = []
        for i, t in enumerate(generate(persona, end)):
            rows.append(
                {
                    "user_id": user_id,
                    "account_id": savings.id if t.account == "savings" else card.id,
                    "posted_at": t.posted_at,
                    "amount": t.amount,
                    "currency": "INR",
                    "description_raw": t.description,
                    "merchant_norm": normalize_merchant(t.description),
                    "category_id": system_category_id(t.category) if t.category else None,
                    "category_source": CategorySource.USER if t.category else CategorySource.NONE,
                    "category_confidence": 1.0 if t.category else None,
                    "source": TxnSource.CSV,
                    "import_hash": hashlib.sha256(f"seed:{persona.key}:{i}".encode()).hexdigest(),
                }
            )
        inserted = await TransactionRepository(s).bulk_insert_ignore_duplicates(rows)
        await UserRepository(s).bump_data_version(user_id)
    await seed_portfolio(db, persona, user_id, end)
    await seed_tax(db, persona, user_id, end)
    return len(inserted)


async def seed_portfolio(db: Database, persona: Persona, uid: uuid.UUID, end: date) -> int:
    """The persona's synthetic fund portfolio. Skipped if the user already has fund
    transactions, so it can backfill demo users seeded before the portfolio existed."""
    async with db.session(uid) as s:
        existing = await s.scalar(
            select(func.count()).select_from(MfTransaction).where(MfTransaction.user_id == uid)
        )
        if existing:
            return 0
        navs = mf_nav_history(end)
        names = {sc.isin: sc.name for sc in MF_SCHEMES}
        parsed = ParsedStatement(
            "csv",
            records=[
                MfRecord(isin, names[isin], folio, d, kind, amount, units, nav)
                for isin, folio, d, kind, amount, units, nav in mf_transactions(persona, navs, end)
            ],
            scheme_meta={sc.isin: {"amc": MF_AMC, "category": sc.category} for sc in MF_SCHEMES},
        )
        svc = PortfolioService(s, uid)
        summary = await svc.store(parsed, MfSource.SEED)
        await PortfolioRepository(s).add_navs(
            [
                {"isin": isin, "nav_date": d, "nav": nav, "source": "seed"}
                for isin, path in navs.items()
                for d, nav in path
            ]
        )
    return summary.rows_imported


#: Deductions a user would add by hand because bank transactions don't show them (ADR-0019).
DEMO_TAX_ENTRIES = {"asha": [("80C", "EPF (employee share, from payslips)", 86_400)]}


async def seed_tax(db: Database, persona: Persona, uid: uuid.UUID, end: date) -> int:
    """Demo manual tax entries for the current financial year; skipped if the user has any."""
    fy = fy_of(end)
    rows = DEMO_TAX_ENTRIES.get(persona.key, [])
    async with db.session(uid) as s:
        if not rows or await s.scalar(
            select(func.count()).select_from(TaxEntry).where(TaxEntry.user_id == uid)
        ):
            return 0
        for section, label, amount in rows:
            s.add(TaxEntry(user_id=uid, fy=fy, kind="manual", section=section, label=label,
                           amount=amount))  # fmt: skip
    return len(rows)


async def run(if_empty: bool, reset: bool, end: date) -> None:
    db = Database(get_settings())
    try:
        async with db.session() as s:
            users = UserRepository(s)
            existing = [await users.by_email(p.email) for p in PERSONAS]
            if reset:
                await s.execute(delete(User).where(User.email.in_([p.email for p in PERSONAS])))
                existing = []
        if any(existing):
            if if_empty:
                for persona, user in zip(PERSONAS, existing, strict=True):
                    if user is not None:
                        n = await seed_portfolio(db, persona, user.id, end)
                        if n:
                            log.info("seed.portfolio_backfilled", email=persona.email, funds=n)
                        if await seed_tax(db, persona, user.id, end):
                            log.info("seed.tax_backfilled", email=persona.email)
                log.info("seed.skipped", reason="demo users exist")
                return
            raise SystemExit("demo users already exist; pass --reset or --if-empty")
        for persona in PERSONAS:
            n = await seed_persona(db, persona, end)
            log.info("seed.persona", email=persona.email, transactions=n, end=str(end))
    finally:
        await db.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--if-empty", action="store_true", help="do nothing if demo users exist")
    parser.add_argument("--reset", action="store_true", help="delete and recreate demo users")
    parser.add_argument(
        "--end",
        type=date.fromisoformat,
        default=None,
        help="last day of seeded data (default: end of previous month)",
    )
    args = parser.parse_args()
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    asyncio.run(run(args.if_empty, args.reset, args.end or default_end(today())))


if __name__ == "__main__":
    main()
