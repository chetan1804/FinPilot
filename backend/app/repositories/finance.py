"""Repositories for accounts, categories, transactions, budgets and goals.

Queries filter by `user_id` explicitly *and* run under RLS: defence in depth.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import Select, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Account,
    Budget,
    Category,
    CategoryCorrection,
    CategoryRule,
    Goal,
    GoalFund,
    ImportBatch,
    Transaction,
)
from app.schemas.finance import TransactionFilter


class AccountRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def list_for_user(self, user_id: uuid.UUID) -> list[Account]:
        stmt = select(Account).where(Account.user_id == user_id).order_by(Account.name)
        return list((await self.s.execute(stmt)).scalars())

    async def get(self, user_id: uuid.UUID, account_id: uuid.UUID) -> Account | None:
        stmt = select(Account).where(Account.user_id == user_id, Account.id == account_id)
        return (await self.s.execute(stmt)).scalar_one_or_none()

    async def by_name(self, user_id: uuid.UUID, name: str) -> Account | None:
        stmt = select(Account).where(
            Account.user_id == user_id, func.lower(Account.name) == name.lower()
        )
        return (await self.s.execute(stmt)).scalar_one_or_none()

    async def add(self, account: Account) -> Account:
        self.s.add(account)
        await self.s.flush()
        return account

    async def delete(self, account: Account) -> None:
        await self.s.delete(account)


class CategoryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def list_for_user(self, user_id: uuid.UUID) -> list[Category]:
        stmt = (
            select(Category)
            .where(or_(Category.user_id.is_(None), Category.user_id == user_id))
            .order_by(Category.name)
        )
        return list((await self.s.execute(stmt)).scalars())

    async def get(self, user_id: uuid.UUID, category_id: uuid.UUID) -> Category | None:
        stmt = select(Category).where(
            Category.id == category_id,
            or_(Category.user_id.is_(None), Category.user_id == user_id),
        )
        return (await self.s.execute(stmt)).scalar_one_or_none()

    async def by_name(self, user_id: uuid.UUID, name: str) -> Category | None:
        """User categories shadow system categories of the same name."""
        stmt = (
            select(Category)
            .where(
                func.lower(Category.name) == name.strip().lower(),
                or_(Category.user_id.is_(None), Category.user_id == user_id),
            )
            .order_by(Category.user_id.is_(None))
        )
        return (await self.s.execute(stmt)).scalars().first()

    async def add(self, category: Category) -> Category:
        self.s.add(category)
        await self.s.flush()
        return category

    async def rules(self, user_id: uuid.UUID) -> list[CategoryRule]:
        stmt = (
            select(CategoryRule)
            .where(or_(CategoryRule.user_id.is_(None), CategoryRule.user_id == user_id))
            .order_by(CategoryRule.priority, CategoryRule.created_at)
        )
        return list((await self.s.execute(stmt)).scalars())

    async def add_rule(self, rule: CategoryRule) -> None:
        self.s.add(rule)
        await self.s.flush()

    async def add_correction(self, correction: CategoryCorrection) -> None:
        self.s.add(correction)
        await self.s.flush()

    async def corrections(self, user_id: uuid.UUID, limit: int = 500) -> list[CategoryCorrection]:
        stmt = (
            select(CategoryCorrection)
            .where(CategoryCorrection.user_id == user_id)
            .order_by(CategoryCorrection.created_at.desc())
            .limit(limit)
        )
        return list((await self.s.execute(stmt)).scalars())


class TransactionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    def _filtered(self, user_id: uuid.UUID, f: TransactionFilter) -> Select[Transaction]:
        stmt = select(Transaction).where(Transaction.user_id == user_id)
        if f.date_from:
            stmt = stmt.where(Transaction.posted_at >= f.date_from)
        if f.date_to:
            stmt = stmt.where(Transaction.posted_at <= f.date_to)
        if f.category_id:
            stmt = stmt.where(Transaction.category_id == f.category_id)
        if f.account_id:
            stmt = stmt.where(Transaction.account_id == f.account_id)
        if f.merchant:
            stmt = stmt.where(Transaction.merchant_norm.ilike(f"%{_escape_like(f.merchant)}%"))
        if f.search:
            stmt = stmt.where(Transaction.description_raw.ilike(f"%{_escape_like(f.search)}%"))
        if f.min_amount is not None:
            stmt = stmt.where(func.abs(Transaction.amount) >= f.min_amount)
        if f.max_amount is not None:
            stmt = stmt.where(func.abs(Transaction.amount) <= f.max_amount)
        if f.direction == "debit":
            stmt = stmt.where(Transaction.amount < 0)
        elif f.direction == "credit":
            stmt = stmt.where(Transaction.amount > 0)
        return stmt

    async def search(
        self, user_id: uuid.UUID, f: TransactionFilter
    ) -> tuple[list[Transaction], int]:
        base = self._filtered(user_id, f)
        total = await self.s.scalar(select(func.count()).select_from(base.subquery()))
        stmt = (
            base.order_by(Transaction.posted_at.desc(), Transaction.id)
            .limit(f.limit)
            .offset(f.offset)
        )
        rows = list((await self.s.execute(stmt)).unique().scalars())
        return rows, int(total or 0)

    async def merchant_exists(self, user_id: uuid.UUID, text: str) -> bool:
        """Any transaction whose normalised merchant contains ``text`` (case-insensitive)."""
        hit = await self.s.scalar(
            select(Transaction.id)
            .where(Transaction.user_id == user_id, Transaction.merchant_norm.ilike(f"%{text}%"))
            .limit(1)
        )
        return hit is not None

    async def get(self, user_id: uuid.UUID, txn_id: uuid.UUID) -> Transaction | None:
        stmt = select(Transaction).where(Transaction.user_id == user_id, Transaction.id == txn_id)
        return (await self.s.execute(stmt)).unique().scalar_one_or_none()

    async def get_many(self, user_id: uuid.UUID, ids: Sequence[uuid.UUID]) -> list[Transaction]:
        if not ids:
            return []
        stmt = select(Transaction).where(Transaction.user_id == user_id, Transaction.id.in_(ids))
        return list((await self.s.execute(stmt)).unique().scalars())

    async def add(self, txn: Transaction) -> Transaction:
        self.s.add(txn)
        await self.s.flush()
        return txn

    async def bulk_insert_ignore_duplicates(self, rows: list[dict[str, Any]]) -> list[uuid.UUID]:
        """Insert rows; rows whose (user_id, import_hash) already exists are skipped.
        Returns the ids actually inserted."""
        if not rows:
            return []
        stmt = (
            insert(Transaction)
            .values(rows)
            .on_conflict_do_nothing(constraint="uq_transactions_user_import_hash")
            .returning(Transaction.id)
        )
        return list((await self.s.execute(stmt)).scalars())

    async def delete(self, txn: Transaction) -> None:
        await self.s.delete(txn)

    async def all_for_user(self, user_id: uuid.UUID) -> list[Transaction]:
        stmt = (
            select(Transaction)
            .where(Transaction.user_id == user_id)
            .order_by(Transaction.posted_at, Transaction.id)
        )
        return list((await self.s.execute(stmt)).unique().scalars())


class BudgetRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def list_for_user(self, user_id: uuid.UUID) -> list[Budget]:
        stmt = select(Budget).where(Budget.user_id == user_id).order_by(Budget.created_at)
        return list((await self.s.execute(stmt)).unique().scalars())

    async def get(self, user_id: uuid.UUID, budget_id: uuid.UUID) -> Budget | None:
        stmt = select(Budget).where(Budget.user_id == user_id, Budget.id == budget_id)
        return (await self.s.execute(stmt)).unique().scalar_one_or_none()

    async def add(self, budget: Budget) -> Budget:
        self.s.add(budget)
        await self.s.flush()
        return budget

    async def delete(self, user_id: uuid.UUID, budget_id: uuid.UUID) -> bool:
        result = await self.s.execute(
            delete(Budget).where(Budget.user_id == user_id, Budget.id == budget_id)
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]


class GoalRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def list_for_user(self, user_id: uuid.UUID) -> list[Goal]:
        stmt = select(Goal).where(Goal.user_id == user_id).order_by(Goal.created_at)
        return list((await self.s.execute(stmt)).scalars())

    async def add(self, goal: Goal) -> Goal:
        self.s.add(goal)
        await self.s.flush()
        return goal

    async def delete(self, user_id: uuid.UUID, goal_id: uuid.UUID) -> bool:
        result = await self.s.execute(
            delete(Goal).where(Goal.user_id == user_id, Goal.id == goal_id)
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def get(self, user_id: uuid.UUID, goal_id: uuid.UUID) -> Goal | None:
        stmt = select(Goal).where(Goal.user_id == user_id, Goal.id == goal_id)
        return (await self.s.execute(stmt)).scalar_one_or_none()

    async def fund_links(self, user_id: uuid.UUID) -> list[GoalFund]:
        stmt = select(GoalFund).where(GoalFund.user_id == user_id)
        return list((await self.s.execute(stmt)).scalars())

    async def set_funds(self, user_id: uuid.UUID, goal_id: uuid.UUID, isins: list[str]) -> None:
        """The goal's funds become exactly ``isins``; a fund linked to another goal moves here."""
        await self.s.execute(
            delete(GoalFund).where(
                GoalFund.user_id == user_id,
                (GoalFund.goal_id == goal_id) | GoalFund.isin.in_(isins),
            )
        )
        await self.s.flush()
        self.s.add_all(GoalFund(goal_id=goal_id, isin=i, user_id=user_id) for i in isins)
        await self.s.flush()


class ImportBatchRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def add(self, batch: ImportBatch) -> ImportBatch:
        self.s.add(batch)
        await self.s.flush()
        return batch


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
