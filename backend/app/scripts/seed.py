"""Seed two demo users with 12 months of synthetic transactions and a synthetic mutual fund
portfolio (three years of SIPs and NAVs).

    python -m app.scripts.seed [--if-empty] [--reset] [--end 2026-11-30]

Runs through the normal service layer as the RLS-subject app role. Seeded history is
pre-labelled (as if the user had categorised it), with `category_source = user`.
"""

from __future__ import annotations

import argparse
import asyncio
import calendar
import hashlib
import uuid
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import delete, func, select

from app.core.clock import today
from app.core.logging import configure_logging, get_logger
from app.core.settings import Settings, get_settings
from app.core.text import normalize_merchant
from app.db.models import (
    Account,
    CategorySource,
    Goal,
    GoalFund,
    InsurancePolicy,
    InsuranceProfile,
    MfSource,
    MfTransaction,
    NetWorthItem,
    RetirementPlan,
    TaxEntry,
    TxnSource,
    User,
)
from app.db.reference import system_category_id
from app.db.session import Database
from app.ingest.mf import MfRecord, ParsedStatement
from app.portfolio.analytics import asset_class, plan_of
from app.portfolio.tax import fy_of
from app.repositories.family import FamilyRepository
from app.repositories.finance import TransactionRepository
from app.repositories.networth import NetWorthRepository
from app.repositories.portfolio import PortfolioRepository
from app.repositories.users import UserRepository
from app.schemas.finance import AccountCreate
from app.scripts.synthetic import (
    DEMO_PASSWORD,
    MF_AMC,
    MF_EXPENSE_RATIOS,
    MF_HOLDINGS,
    MF_SCHEMES,
    PERSONAS,
    Persona,
    default_end,
    generate,
    mf_nav_history,
    mf_transactions,
    seed_months,
)
from app.services.auth import AuthService
from app.services.finance import FinanceService
from app.services.networth import NetWorthService
from app.services.portfolio import PortfolioService

log = get_logger(__name__)


def demo_password(settings: Settings) -> str:
    """The published demo password locally; in production SEED_DEMO_PASSWORD, which must not be
    the published one, because the README and the repository are public."""
    chosen = settings.seed_demo_password.get_secret_value() if settings.seed_demo_password else None
    if not settings.is_production:
        return chosen or DEMO_PASSWORD
    if not chosen or chosen == DEMO_PASSWORD or len(chosen) < 12:
        raise SystemExit(
            "production seed needs SEED_DEMO_PASSWORD: at least 12 characters and not the "
            "published demo password"
        )
    return chosen


async def seed_persona(db: Database, persona: Persona, end: date) -> int:
    settings = get_settings()
    async with db.session() as s:
        user = await AuthService(s, settings).register(
            persona.email, demo_password(settings), persona.display_name
        )
        # The demo admin sees LLM usage across all users: local only.
        if persona.key == "asha" and not settings.is_production:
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
    await seed_net_worth(db, persona, user_id, end)
    await seed_goals(db, persona, user_id, end)
    await seed_retirement(db, persona, user_id)
    await seed_insurance(db, persona, user_id, end)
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


#: persona -> (side, kind, name, amount, rate %, EMI, linked to the savings account).
#: Synthetic figures, dated at the start of the seeded year so the trend can be back-filled.
#: loan name -> day of the month its EMI is debited
DEMO_EMI_DAYS = {"Car loan": 5, "Education loan": 10}
DEMO_NET_WORTH: dict[str, list[tuple[str, str, str, int, float | None, int | None, bool]]] = {
    "asha": [
        ("asset", "bank", "HDFC Savings", 85_000, None, None, True),
        ("asset", "fd", "SBI fixed deposit", 300_000, 7.1, None, False),
        ("asset", "ppf", "PPF account", 420_000, 7.1, None, False),
        ("asset", "epf", "EPF balance", 610_000, 8.25, None, False),
        ("asset", "gold", "Gold jewellery and coins", 180_000, None, None, False),
        ("liability", "car_loan", "Car loan", 420_000, 9.5, 11_500, False),
    ],
    "rohan": [
        ("asset", "bank", "HDFC Savings", 40_000, None, None, True),
        ("asset", "fd", "Bank FD", 150_000, 6.8, None, False),
        ("liability", "education_loan", "Education loan", 260_000, 10.5, 8_200, False),
    ],
}


#: persona -> (name, target in today's money, years from the seed end or None, saved,
#: inflation %, expected return %, yearly step-up %, linked fund ISINs)
DEMO_GOALS: dict[str, list[tuple[str, int, int | None, int, int, int, int, tuple[str, ...]]]] = {
    "asha": [
        ("Daughter's college", 2_500_000, 12, 0, 8, 12, 10, ("INF0DEMO0002", "INF0DEMO0003")),
        ("House down payment", 700_000, 5, 0, 6, 10, 0, ("INF0DEMO0001", "INF0DEMO0004")),
        ("Emergency fund", 300_000, None, 210_000, 6, 7, 0, ()),
    ],
    "rohan": [
        ("New car", 800_000, 3, 50_000, 5, 10, 0, ("INF0DEMO0001", "INF0DEMO0002")),
    ],
}


async def seed_goals(db: Database, persona: Persona, uid: uuid.UUID, end: date) -> int:
    """Demo savings goals with plan assumptions and linked funds. Skipped if the user already
    has goals."""
    rows = DEMO_GOALS.get(persona.key, [])
    async with db.session(uid) as s:
        if not rows or await s.scalar(
            select(func.count()).select_from(Goal).where(Goal.user_id == uid)
        ):
            return 0
        for name, target, years, saved, inflation, ret, step, isins in rows:
            goal = Goal(
                user_id=uid, name=name, target_amount=Decimal(target), saved_amount=Decimal(saved),
                target_date=date(end.year + years, end.month, 1) if years else None,
                inflation_pct=Decimal(inflation), expected_return_pct=Decimal(ret),
                step_up_pct=Decimal(step),
            )  # fmt: skip
            s.add(goal)
            await s.flush()
            s.add_all(GoalFund(goal_id=goal.id, isin=i, user_id=uid) for i in isins)
        await UserRepository(s).bump_data_version(uid)
    return len(rows)


#: persona -> (birth year, retire age, life expectancy, monthly EPF/NPS contribution, fund ISINs).
#: Living costs are left empty so they come from the persona's spending.
DEMO_RETIREMENT: dict[str, tuple[int, int, int, int, tuple[str, ...]]] = {
    "asha": (1992, 58, 85, 9_600, ("INF0DEMO0006",)),
}


async def seed_retirement(db: Database, persona: Persona, uid: uuid.UUID) -> bool:
    """A demo retirement plan; skipped if the user already has one."""
    row = DEMO_RETIREMENT.get(persona.key)
    async with db.session(uid) as s:
        if row is None:
            return False
        existing = await s.scalar(select(RetirementPlan).where(RetirementPlan.user_id == uid))
        if existing is not None:
            return False
        birth, retire, life, contribution, isins = row
        s.add(RetirementPlan(
            user_id=uid, birth_year=birth, retire_age=retire, life_expectancy=life,
            monthly_contribution=Decimal(contribution), isins=list(isins),
            inflation_pct=Decimal(6), pre_return_pct=Decimal(12), post_return_pct=Decimal(7),
            step_up_pct=Decimal(5),
        ))  # fmt: skip
    return True


#: persona -> (dependents, policies: kind, name, cover, premium, frequency, due in days, employer)
DEMO_INSURANCE: dict[str, tuple[int, list[tuple[str, str, int, int, str, int | None, bool]]]] = {
    "asha": (2, [
        ("term", "Demo Life Term Plan (synthetic)", 10_000_000, 1_150, "monthly", 9, False),
        ("health", "Employer group health (synthetic)", 500_000, 0, "yearly", None, True),
    ]),
}  # fmt: skip


async def seed_insurance(db: Database, persona: Persona, uid: uuid.UUID, end: date) -> bool:
    """Demo policies and an insurance profile; skipped if the user already has a profile.
    The LIC premium in the demo bank data is left out on purpose, so it shows as found."""
    row = DEMO_INSURANCE.get(persona.key)
    async with db.session(uid) as s:
        if row is None:
            return False
        existing = await s.scalar(select(InsuranceProfile).where(InsuranceProfile.user_id == uid))
        if existing is not None:
            return False
        dependents, policies = row
        s.add(InsuranceProfile(user_id=uid, dependents=dependents, income_multiple=10,
                               health_target=Decimal(1_000_000)))  # fmt: skip
        for kind, name, cover, premium, frequency, due_in, employer in policies:
            s.add(InsurancePolicy(
                user_id=uid, kind=kind, name=name, cover=Decimal(cover), premium=Decimal(premium),
                frequency=frequency, employer=employer,
                next_due=end + timedelta(days=due_in) if due_in is not None else None,
            ))  # fmt: skip
    return True


#: (owner, viewer): the owner shares a read-only summary with the viewer (ADR-0026).
DEMO_FAMILY = [("rohan", "asha")]


async def seed_family(db: Database) -> int:
    """Demo family shares between the personas; existing shares are left alone."""
    emails = {p.key: p.email for p in PERSONAS}
    added = 0
    for owner_key, viewer_key in DEMO_FAMILY:
        async with db.session() as s:
            users = UserRepository(s)
            owner = await users.by_email(emails[owner_key])
            viewer = await users.by_email(emails[viewer_key])
        if owner is None or viewer is None:
            continue
        async with db.session(owner.id) as s:
            repo = FamilyRepository(s)
            if not await repo.exists(owner.id, viewer.id):
                await repo.add(owner.id, viewer.id)
                added += 1
    return added


async def seed_net_worth(db: Database, persona: Persona, uid: uuid.UUID, end: date) -> int:
    """Demo assets and loans, plus monthly snapshots back-filled from the portfolio history.
    Skipped if the user already has items."""
    rows = DEMO_NET_WORTH.get(persona.key, [])
    y, m = seed_months(end)[0]
    start = date(y, m, 1) - timedelta(days=1)
    async with db.session(uid) as s:
        if not rows or await s.scalar(
            select(func.count()).select_from(NetWorthItem).where(NetWorthItem.user_id == uid)
        ):
            return 0
        savings = await s.scalar(
            select(Account.id).where(Account.user_id == uid, Account.name == "HDFC Savings")
        )
        for side, kind, name, amount, rate, emi, linked in rows:
            s.add(NetWorthItem(
                user_id=uid, side=side, kind=kind, name=name, amount=amount, as_of=start,
                rate_pct=rate, emi=emi, emi_day=DEMO_EMI_DAYS.get(name) if emi else None,
                account_id=savings if linked else None,
            ))  # fmt: skip
        await s.flush()
        svc = NetWorthService(s, uid)
        history = {p.month: p.value for p in (await PortfolioService(s, uid).history()).points}
        current = today().isoformat()[:7]
        for yy, mm in seed_months(end):
            month = f"{yy:04d}-{mm:02d}"
            if month == current:
                continue
            month_end = date(yy, mm, calendar.monthrange(yy, mm)[1])
            assets, liabilities = await svc.totals_at(month_end, history.get(month, Decimal(0)))
            await NetWorthRepository(s).save_snapshot(uid, month, assets, liabilities, "seed")
    return len(rows)


async def seed_fund_data(db: Database, end: date) -> None:
    """Shared reference data for the demo schemes (ADR-0021): every scheme row, including ones
    no persona holds (the direct twin of a regular plan), expense ratios and top holdings.
    Idempotent, so it also back-fills databases seeded before this existed."""
    async with db.session() as s:
        repo = PortfolioRepository(s)
        await repo.add_schemes([
            {"isin": sc.isin, "name": sc.name, "amc": MF_AMC, "category": sc.category,
             "asset_class": asset_class(sc.category, sc.name), "plan": plan_of(sc.name)}
            for sc in MF_SCHEMES
        ])  # fmt: skip
        await repo.set_expense_ratios(
            {isin: Decimal(str(ter)) for isin, ter in MF_EXPENSE_RATIOS.items()}
        )
        disclosed = date(end.year, end.month, 1) - timedelta(days=1)
        for isin, rows in MF_HOLDINGS.items():
            await repo.replace_holdings(
                isin, disclosed, [(h, sector, Decimal(str(w))) for h, sector, w in rows]
            )


async def run(if_empty: bool, reset: bool, end: date) -> None:
    demo_password(get_settings())  # fail before writing anything
    db = Database(get_settings())
    try:
        await seed_fund_data(db, end)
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
                        if await seed_net_worth(db, persona, user.id, end):
                            log.info("seed.net_worth_backfilled", email=persona.email)
                        if await seed_goals(db, persona, user.id, end):
                            log.info("seed.goals_backfilled", email=persona.email)
                        if await seed_retirement(db, persona, user.id):
                            log.info("seed.retirement_backfilled", email=persona.email)
                        if await seed_insurance(db, persona, user.id, end):
                            log.info("seed.insurance_backfilled", email=persona.email)
                if await seed_family(db):
                    log.info("seed.family_backfilled")
                log.info("seed.skipped", reason="demo users exist")
                return
            raise SystemExit("demo users already exist; pass --reset or --if-empty")
        for persona in PERSONAS:
            n = await seed_persona(db, persona, end)
            log.info("seed.persona", email=persona.email, transactions=n, end=str(end))
        await seed_family(db)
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
