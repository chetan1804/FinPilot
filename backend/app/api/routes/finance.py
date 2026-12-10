from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.deps import SessionDep, UserIdDep, rate_limit
from app.api.errors import ErrorResponse
from app.schemas.finance import (
    AccountCreate,
    AccountOut,
    AccountUpdate,
    BudgetCreate,
    BudgetOut,
    CategoryCreate,
    CategoryOut,
    GoalCreate,
    GoalOut,
    TransactionCreate,
    TransactionFilter,
    TransactionOut,
    TransactionPage,
    TransactionUpdate,
)
from app.services.finance import FinanceService, to_category_out, to_txn_out

router = APIRouter(
    tags=["finance"],
    dependencies=[rate_limit("api")],  # type: ignore[list-item]
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
)


# ----------------------------------------------------------------------------- accounts


@router.get("/accounts", response_model=list[AccountOut])
async def list_accounts(session: SessionDep, user_id: UserIdDep) -> list[AccountOut]:
    accounts = await FinanceService(session, user_id).list_accounts()
    return [AccountOut.model_validate(a) for a in accounts]


@router.post("/accounts", response_model=AccountOut, status_code=status.HTTP_201_CREATED)
async def create_account(
    body: AccountCreate, session: SessionDep, user_id: UserIdDep
) -> AccountOut:
    return AccountOut.model_validate(await FinanceService(session, user_id).create_account(body))


@router.patch("/accounts/{account_id}", response_model=AccountOut)
async def update_account(
    account_id: uuid.UUID, body: AccountUpdate, session: SessionDep, user_id: UserIdDep
) -> AccountOut:
    account = await FinanceService(session, user_id).update_account(account_id, body)
    return AccountOut.model_validate(account)


@router.delete("/accounts/{account_id}", status_code=204)
async def delete_account(account_id: uuid.UUID, session: SessionDep, user_id: UserIdDep) -> None:
    await FinanceService(session, user_id).delete_account(account_id)


# ----------------------------------------------------------------------------- categories


@router.get("/categories", response_model=list[CategoryOut])
async def list_categories(session: SessionDep, user_id: UserIdDep) -> list[CategoryOut]:
    return [to_category_out(c) for c in await FinanceService(session, user_id).list_categories()]


@router.post("/categories", response_model=CategoryOut, status_code=201)
async def create_category(
    body: CategoryCreate, session: SessionDep, user_id: UserIdDep
) -> CategoryOut:
    return to_category_out(await FinanceService(session, user_id).create_category(body))


# ----------------------------------------------------------------------------- transactions


@router.get("/transactions", response_model=TransactionPage)
async def list_transactions(
    session: SessionDep, user_id: UserIdDep, f: Annotated[TransactionFilter, Query()]
) -> TransactionPage:
    rows, total = await FinanceService(session, user_id).search_transactions(f)
    return TransactionPage(
        items=[to_txn_out(t) for t in rows], total=total, limit=f.limit, offset=f.offset
    )


@router.post("/transactions", response_model=TransactionOut, status_code=201)
async def add_transaction(
    body: TransactionCreate, session: SessionDep, user_id: UserIdDep
) -> TransactionOut:
    return to_txn_out(await FinanceService(session, user_id).add_transaction(body))


@router.get("/transactions/{txn_id}", response_model=TransactionOut)
async def get_transaction(
    txn_id: uuid.UUID, session: SessionDep, user_id: UserIdDep
) -> TransactionOut:
    return to_txn_out(await FinanceService(session, user_id).get_transaction(txn_id))


@router.patch("/transactions/{txn_id}", response_model=TransactionOut)
async def update_transaction(
    txn_id: uuid.UUID, body: TransactionUpdate, session: SessionDep, user_id: UserIdDep
) -> TransactionOut:
    return to_txn_out(await FinanceService(session, user_id).update_transaction(txn_id, body))


@router.delete("/transactions/{txn_id}", status_code=204)
async def delete_transaction(txn_id: uuid.UUID, session: SessionDep, user_id: UserIdDep) -> None:
    await FinanceService(session, user_id).delete_transaction(txn_id)


# ----------------------------------------------------------------------------- budgets & goals


@router.get("/budgets", response_model=list[BudgetOut])
async def list_budgets(session: SessionDep, user_id: UserIdDep) -> list[BudgetOut]:
    return [
        BudgetOut.model_validate(b) for b in await FinanceService(session, user_id).list_budgets()
    ]


@router.post("/budgets", response_model=BudgetOut, status_code=201)
async def create_budget(body: BudgetCreate, session: SessionDep, user_id: UserIdDep) -> BudgetOut:
    return BudgetOut.model_validate(await FinanceService(session, user_id).create_budget(body))


@router.delete("/budgets/{budget_id}", status_code=204)
async def delete_budget(budget_id: uuid.UUID, session: SessionDep, user_id: UserIdDep) -> None:
    await FinanceService(session, user_id).delete_budget(budget_id)


@router.get("/goals", response_model=list[GoalOut])
async def list_goals(session: SessionDep, user_id: UserIdDep) -> list[GoalOut]:
    return [GoalOut.model_validate(g) for g in await FinanceService(session, user_id).list_goals()]


@router.post("/goals", response_model=GoalOut, status_code=201)
async def create_goal(body: GoalCreate, session: SessionDep, user_id: UserIdDep) -> GoalOut:
    return GoalOut.model_validate(await FinanceService(session, user_id).create_goal(body))


@router.delete("/goals/{goal_id}", status_code=204)
async def delete_goal(goal_id: uuid.UUID, session: SessionDep, user_id: UserIdDep) -> None:
    await FinanceService(session, user_id).delete_goal(goal_id)
