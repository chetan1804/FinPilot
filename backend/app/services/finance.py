"""Business logic for accounts, categories, transactions, budgets and goals."""

from __future__ import annotations

import re
import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationFailedError
from app.core.money import q
from app.core.text import normalize_merchant
from app.db.models import (
    Account,
    Budget,
    Category,
    CategoryCorrection,
    CategorySource,
    Goal,
    Transaction,
    TxnSource,
)
from app.repositories.finance import (
    AccountRepository,
    BudgetRepository,
    CategoryRepository,
    GoalRepository,
    TransactionRepository,
)
from app.repositories.users import UserRepository
from app.schemas.finance import (
    AccountCreate,
    AccountUpdate,
    BudgetCreate,
    CategoryCreate,
    CategoryOut,
    GoalCreate,
    TransactionCreate,
    TransactionFilter,
    TransactionOut,
    TransactionUpdate,
)


def to_txn_out(txn: Transaction) -> TransactionOut:
    out = TransactionOut.model_validate(txn)
    out.category_name = txn.category.name if txn.category else None
    return out


def to_category_out(category: Category) -> CategoryOut:
    out = CategoryOut.model_validate(category)
    out.is_system = category.user_id is None
    return out


def _norm_category(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower().replace("&", "and"))


class FinanceService:
    def __init__(self, session: AsyncSession, user_id: uuid.UUID) -> None:
        self.user_id = user_id
        self.accounts = AccountRepository(session)
        self.categories = CategoryRepository(session)
        self.txns = TransactionRepository(session)
        self.budgets = BudgetRepository(session)
        self.goals = GoalRepository(session)
        self.users = UserRepository(session)

    async def _changed(self) -> None:
        """Bump the per-user data version (invalidates the semantic cache)."""
        await self.users.bump_data_version(self.user_id)

    # ------------------------------------------------------------------ accounts

    async def list_accounts(self) -> list[Account]:
        return await self.accounts.list_for_user(self.user_id)

    async def get_account(self, account_id: uuid.UUID) -> Account:
        account = await self.accounts.get(self.user_id, account_id)
        if account is None:
            raise NotFoundError("account not found")
        return account

    async def create_account(self, data: AccountCreate) -> Account:
        if await self.accounts.by_name(self.user_id, data.name):
            raise ConflictError("an account with this name already exists")
        return await self.accounts.add(Account(user_id=self.user_id, **data.model_dump()))

    async def update_account(self, account_id: uuid.UUID, data: AccountUpdate) -> Account:
        account = await self.get_account(account_id)
        for key, value in data.model_dump(exclude_unset=True).items():
            setattr(account, key, value)
        return account

    async def delete_account(self, account_id: uuid.UUID) -> None:
        await self.accounts.delete(await self.get_account(account_id))
        await self._changed()

    # ------------------------------------------------------------------ categories

    async def list_categories(self) -> list[Category]:
        return await self.categories.list_for_user(self.user_id)

    async def create_category(self, data: CategoryCreate) -> Category:
        existing = await self.categories.by_name(self.user_id, data.name)
        if existing is not None and existing.user_id == self.user_id:
            raise ConflictError("category already exists")
        if data.parent_id and not await self.categories.get(self.user_id, data.parent_id):
            raise NotFoundError("parent category not found")
        return await self.categories.add(Category(user_id=self.user_id, **data.model_dump()))

    async def resolve_category(self, category_id: uuid.UUID) -> Category:
        category = await self.categories.get(self.user_id, category_id)
        if category is None:
            raise NotFoundError("category not found")
        return category

    async def has_merchant(self, text: str) -> bool:
        text = text.strip().lower()
        return bool(text) and await self.txns.merchant_exists(self.user_id, text)

    async def category_by_name(self, name: str) -> Category:
        """Exact (case-insensitive) match first, then a forgiving match: '&' vs 'and',
        punctuation, singular/plural and unique prefixes ("food and dining", "grocery")."""
        category = await self.categories.by_name(self.user_id, name)
        if category is not None:
            return category
        wanted = _norm_category(name)
        candidates = await self.categories.list_for_user(self.user_id)

        def exact(n: str) -> bool:
            return _norm_category(n) == wanted

        def plural(n: str) -> bool:
            return _norm_category(n).rstrip("s") == wanted.rstrip("s")

        def prefix(n: str) -> bool:
            return bool(wanted) and _norm_category(n).startswith(wanted)

        def contains(n: str) -> bool:
            return len(wanted) >= 4 and wanted.rstrip("s") in _norm_category(n)

        for test in (exact, plural, prefix, contains):
            matches = [c for c in candidates if test(c.name)]
            if len(matches) == 1:
                return matches[0]
        names = ", ".join(sorted(c.name for c in candidates))
        raise NotFoundError(f"unknown category {name!r}; categories are: {names}")

    # ------------------------------------------------------------------ transactions

    async def search_transactions(self, f: TransactionFilter) -> tuple[list[Transaction], int]:
        return await self.txns.search(self.user_id, f)

    async def get_transaction(self, txn_id: uuid.UUID) -> Transaction:
        txn = await self.txns.get(self.user_id, txn_id)
        if txn is None:
            raise NotFoundError("transaction not found")
        return txn

    async def add_transaction(
        self, data: TransactionCreate, *, source: TxnSource = TxnSource.MANUAL
    ) -> Transaction:
        account = await self.get_account(data.account_id)
        category_source = CategorySource.NONE
        if data.category_id is not None:
            await self.resolve_category(data.category_id)
            category_source = CategorySource.USER
        txn = await self.txns.add(
            Transaction(
                user_id=self.user_id,
                account_id=account.id,
                posted_at=data.posted_at,
                amount=q(data.amount),
                currency=data.currency.upper(),
                description_raw=data.description,
                merchant_norm=normalize_merchant(data.description),
                category_id=data.category_id,
                category_source=category_source,
                category_confidence=1.0 if data.category_id else None,
                source=source,
                notes=data.notes,
            )
        )
        await self._changed()
        return await self.get_transaction(txn.id)

    async def update_transaction(self, txn_id: uuid.UUID, data: TransactionUpdate) -> Transaction:
        txn = await self.get_transaction(txn_id)
        fields = data.model_dump(exclude_unset=True)
        if "category_id" in fields:
            if fields["category_id"] is None:
                raise ValidationFailedError("category_id cannot be cleared; pick a category")
            await self.recategorize(txn_id, fields.pop("category_id"))
        if "description" in fields:
            txn.description_raw = fields.pop("description")
            txn.merchant_norm = normalize_merchant(txn.description_raw)
        if "notes" in fields:
            txn.notes = fields.pop("notes")
        await self._changed()
        return await self.get_transaction(txn_id)

    async def recategorize(self, txn_id: uuid.UUID, category_id: uuid.UUID) -> Transaction:
        """Set a transaction's category as a user correction (feeds the categoriser)."""
        txn = await self.get_transaction(txn_id)
        category = await self.resolve_category(category_id)
        if txn.category_id != category.id:
            await self.categories.add_correction(
                CategoryCorrection(
                    user_id=self.user_id,
                    transaction_id=txn.id,
                    from_category_id=txn.category_id,
                    to_category_id=category.id,
                    merchant_norm=txn.merchant_norm,
                    description_raw=txn.description_raw,
                )
            )
        txn.category = category
        txn.category_source = CategorySource.USER
        txn.category_confidence = 1.0
        await self._changed()
        return txn

    async def delete_transaction(self, txn_id: uuid.UUID) -> None:
        await self.txns.delete(await self.get_transaction(txn_id))
        await self._changed()

    # ------------------------------------------------------------------ budgets & goals

    async def list_budgets(self) -> list[Budget]:
        return await self.budgets.list_for_user(self.user_id)

    async def create_budget(self, data: BudgetCreate) -> Budget:
        if data.category_id is not None:
            await self.resolve_category(data.category_id)
        starts_on = date(data.starts_on.year, data.starts_on.month, 1)
        budget = await self.budgets.add(
            Budget(
                user_id=self.user_id,
                category_id=data.category_id,
                amount=q(data.amount),
                period=data.period,
                starts_on=starts_on,
            )
        )
        await self._changed()
        return budget

    async def delete_budget(self, budget_id: uuid.UUID) -> None:
        if not await self.budgets.delete(self.user_id, budget_id):
            raise NotFoundError("budget not found")
        await self._changed()

    async def list_goals(self) -> list[Goal]:
        return await self.goals.list_for_user(self.user_id)

    async def create_goal(self, data: GoalCreate) -> Goal:
        goal = await self.goals.add(
            Goal(
                user_id=self.user_id,
                name=data.name,
                target_amount=q(data.target_amount),
                saved_amount=q(data.saved_amount or Decimal("0")),
                target_date=data.target_date,
            )
        )
        await self._changed()
        return goal

    async def delete_goal(self, goal_id: uuid.UUID) -> None:
        if not await self.goals.delete(self.user_id, goal_id):
            raise NotFoundError("goal not found")
        await self._changed()
