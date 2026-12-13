"""ORM models. Every user-owned table carries `user_id` and is protected by Row-Level Security
(policies are created in the migrations, see docs/adr/0004-rls-and-safe-text-to-sql.md)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import EMBEDDING_DIM, Base, Timestamped, UUIDPk

MONEY = Numeric(14, 2)


def _enum(cls: type[StrEnum], name: str) -> Enum:
    return Enum(cls, name=name, values_callable=lambda e: [m.value for m in e])


class CategorySource(StrEnum):
    RULE = "rule"
    KNN = "knn"
    LLM = "llm"
    USER = "user"
    NONE = "none"


class TxnSource(StrEnum):
    CSV = "csv"
    RECEIPT = "receipt"
    MANUAL = "manual"


class CategoryKind(StrEnum):
    EXPENSE = "expense"
    INCOME = "income"
    TRANSFER = "transfer"


class ProposalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"
    FAILED = "failed"


# ----------------------------------------------------------------------------- identity


class User(UUIDPk, Timestamped, Base):
    """Not under RLS: looked up by email before a user context exists. The Text-to-SQL role has
    no grant on this table."""

    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    base_currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    data_version: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)

    __table_args__ = (Index("uq_users_email_lower", text("lower(email)"), unique=True),)


class RefreshToken(UUIDPk, Timestamped, Base):
    __tablename__ = "refresh_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    family: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ApiToken(UUIDPk, Timestamped, Base):
    """Personal access tokens (used by the MCP server)."""

    __tablename__ = "api_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    scopes: Mapped[list[str]] = mapped_column(ARRAY(String), nullable=False, default=list)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# ----------------------------------------------------------------------------- finance


class Account(UUIDPk, Timestamped, Base):
    __tablename__ = "accounts"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    institution: Mapped[str | None] = mapped_column(String(120))
    account_type: Mapped[str] = mapped_column(String(30), nullable=False, default="savings")
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")

    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_accounts_user_name"),)


class Category(UUIDPk, Base):
    """System categories have `user_id IS NULL` and are readable by everyone."""

    __tablename__ = "categories"

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    kind: Mapped[CategoryKind] = mapped_column(
        _enum(CategoryKind, "category_kind"), nullable=False, default=CategoryKind.EXPENSE
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("categories.id"))

    __table_args__ = (
        Index(
            "uq_categories_scope_name",
            text("coalesce(user_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            text("lower(name)"),
            unique=True,
        ),
    )


class Transaction(UUIDPk, Timestamped, Base):
    __tablename__ = "transactions"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    posted_at: Mapped[date] = mapped_column(Date, nullable=False)
    # Signed: negative = money out (debit), positive = money in (credit).
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="INR")
    description_raw: Mapped[str] = mapped_column(Text, nullable=False)
    merchant_norm: Mapped[str | None] = mapped_column(String(160))
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL")
    )
    category_source: Mapped[CategorySource] = mapped_column(
        _enum(CategorySource, "category_source"), nullable=False, default=CategorySource.NONE
    )
    category_confidence: Mapped[float | None] = mapped_column(Float)
    source: Mapped[TxnSource] = mapped_column(
        _enum(TxnSource, "txn_source"), nullable=False, default=TxnSource.MANUAL
    )
    import_hash: Mapped[str | None] = mapped_column(String(64))
    import_batch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("import_batches.id", ondelete="SET NULL")
    )
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL")
    )
    notes: Mapped[str | None] = mapped_column(Text)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))

    category: Mapped[Category | None] = relationship(lazy="joined")
    account: Mapped[Account] = relationship(lazy="joined")

    __table_args__ = (
        UniqueConstraint("user_id", "import_hash", name="uq_transactions_user_import_hash"),
        Index("ix_transactions_user_posted", "user_id", "posted_at"),
        Index("ix_transactions_user_category", "user_id", "category_id"),
        Index("ix_transactions_user_merchant", "user_id", "merchant_norm"),
        Index(
            "ix_transactions_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        CheckConstraint("amount <> 0", name="nonzero_amount"),
    )


class ImportBatch(UUIDPk, Timestamped, Base):
    __tablename__ = "import_batches"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mapper: Mapped[str] = mapped_column(String(60), nullable=False)
    rows_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_imported: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rows_skipped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    errors: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)


class CategoryRule(UUIDPk, Timestamped, Base):
    """Merchant/description pattern -> category. System rules have `user_id IS NULL`."""

    __tablename__ = "category_rules"

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    pattern: Mapped[str] = mapped_column(String(200), nullable=False)
    category_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("categories.id", ondelete="CASCADE"), nullable=False
    )
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    origin: Mapped[str] = mapped_column(String(20), nullable=False, default="system")


class CategoryCorrection(UUIDPk, Timestamped, Base):
    __tablename__ = "category_corrections"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False
    )
    from_category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL")
    )
    to_category_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("categories.id", ondelete="CASCADE"), nullable=False
    )
    merchant_norm: Mapped[str | None] = mapped_column(String(160))
    description_raw: Mapped[str] = mapped_column(Text, nullable=False)


class Budget(UUIDPk, Timestamped, Base):
    __tablename__ = "budgets"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("categories.id", ondelete="CASCADE")
    )
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    period: Mapped[str] = mapped_column(String(10), nullable=False, default="monthly")
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)

    category: Mapped[Category | None] = relationship(lazy="joined")

    __table_args__ = (
        CheckConstraint("amount > 0", name="positive_amount"),
        CheckConstraint("period in ('monthly','weekly','yearly')", name="valid_period"),
    )


class Goal(UUIDPk, Timestamped, Base):
    __tablename__ = "goals"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    target_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    saved_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    target_date: Mapped[date | None] = mapped_column(Date)
    # Goal plan (ADR-0022): the target is in today's money and grows with inflation.
    inflation_pct: Mapped[Decimal] = mapped_column(
        Numeric(4, 2), nullable=False, default=Decimal("6"), server_default="6"
    )
    expected_return_pct: Mapped[Decimal] = mapped_column(
        Numeric(4, 2), nullable=False, default=Decimal("12"), server_default="12"
    )
    step_up_pct: Mapped[Decimal] = mapped_column(
        Numeric(4, 2), nullable=False, default=Decimal("0"), server_default="0"
    )

    __table_args__ = (
        CheckConstraint("target_amount > 0", name="positive_target"),
        CheckConstraint("inflation_pct >= 0 AND inflation_pct <= 15", name="inflation_range"),
        CheckConstraint(
            "expected_return_pct >= 0 AND expected_return_pct <= 30", name="return_range"
        ),
        CheckConstraint("step_up_pct >= 0 AND step_up_pct <= 50", name="step_up_range"),
    )


class RetirementPlan(Base):
    """A user's retirement plan (ADR-0023): one per user. Funds in ``isins`` count toward it
    (a fund already linked to a goal does not); EPF, PPF and NPS come from net worth."""

    __tablename__ = "retirement_plans"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    birth_year: Mapped[int] = mapped_column(Integer, nullable=False)
    retire_age: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    life_expectancy: Mapped[int] = mapped_column(Integer, nullable=False, default=85)
    monthly_expenses: Mapped[Decimal | None] = mapped_column(MONEY)  # None: from spending
    inflation_pct: Mapped[Decimal] = mapped_column(Numeric(4, 2), nullable=False, default=6)
    pre_return_pct: Mapped[Decimal] = mapped_column(Numeric(4, 2), nullable=False, default=12)
    post_return_pct: Mapped[Decimal] = mapped_column(Numeric(4, 2), nullable=False, default=7)
    step_up_pct: Mapped[Decimal] = mapped_column(Numeric(4, 2), nullable=False, default=0)
    monthly_contribution: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=0)
    isins: Mapped[list[str]] = mapped_column(ARRAY(String(12)), nullable=False, default=list)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint("birth_year BETWEEN 1920 AND 2015", name="birth_year_range"),
        CheckConstraint(
            "retire_age BETWEEN 30 AND 80 AND life_expectancy BETWEEN retire_age + 1 AND 105",
            name="ages",
        ),
        CheckConstraint(
            "inflation_pct BETWEEN 0 AND 15 AND pre_return_pct BETWEEN 0 AND 30 "
            "AND post_return_pct BETWEEN 0 AND 20 AND step_up_pct BETWEEN 0 AND 50",
            name="rates",
        ),
        CheckConstraint("monthly_contribution >= 0", name="nonnegative_contribution"),
    )


class InsurancePolicy(UUIDPk, Timestamped, Base):
    """A policy the user holds (ADR-0025): term, health, other life cover or personal accident.
    ``employer`` marks group cover through a job, which ends when the job does."""

    __tablename__ = "insurance_policies"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    cover: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    premium: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=0)
    frequency: Mapped[str] = mapped_column(String(12), nullable=False, default="yearly")
    next_due: Mapped[date | None] = mapped_column(Date)
    employer: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (
        CheckConstraint("kind IN ('term', 'health', 'life', 'accident')", name="valid_kind"),
        CheckConstraint(
            "frequency IN ('monthly', 'quarterly', 'half_yearly', 'yearly')", name="valid_frequency"
        ),
        CheckConstraint("cover > 0 AND premium >= 0", name="amounts"),
    )


class InsuranceProfile(Base):
    """What the insurance check needs besides the policies (ADR-0025): one row per user."""

    __tablename__ = "insurance_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    annual_income: Mapped[Decimal | None] = mapped_column(MONEY)  # None: from the tax profile
    dependents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    income_multiple: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    health_target: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=1_000_000)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint(
            "dependents BETWEEN 0 AND 20 AND income_multiple BETWEEN 1 AND 30 "
            "AND health_target > 0 AND (annual_income IS NULL OR annual_income >= 0)",
            name="ranges",
        ),
    )


class FamilyShare(UUIDPk, Timestamped, Base):
    """``owner_id`` lets ``viewer_id`` see a read-only summary of their money (ADR-0026).

    Created by the owner only; either side can remove it. RLS shows a row to both sides and
    nobody else. The summary itself is read in a session under the owner's own context, so the
    policies on the data tables stay owner-only."""

    __tablename__ = "family_shares"

    owner_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    viewer_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )

    __table_args__ = (
        UniqueConstraint("owner_id", "viewer_id", name="uq_family_shares_pair"),
        CheckConstraint("owner_id <> viewer_id", name="not_self"),
    )


class GoalFund(Base):
    """A fund the user has set aside for a goal (ADR-0022). Its value counts as the goal's
    corpus and its active SIP as the goal's monthly SIP. A fund belongs to one goal at most."""

    __tablename__ = "goal_funds"

    goal_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("goals.id", ondelete="CASCADE"), primary_key=True
    )
    isin: Mapped[str] = mapped_column(String(12), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )

    __table_args__ = (UniqueConstraint("user_id", "isin", name="uq_goal_funds_user_isin"),)


class FxRate(Base):
    """Shared reference data (no RLS)."""

    __tablename__ = "fx_rates"

    currency: Mapped[str] = mapped_column(String(3), primary_key=True)
    as_of: Mapped[date] = mapped_column(Date, primary_key=True)
    rate_to_base: Mapped[Decimal] = mapped_column(Numeric(18, 8), nullable=False)


# ----------------------------------------------------------------------------- mutual funds


class MfTxnType(StrEnum):
    PURCHASE = "purchase"
    SIP = "sip"
    REDEMPTION = "redemption"
    SWITCH_IN = "switch_in"
    SWITCH_OUT = "switch_out"
    DIVIDEND_REINVEST = "dividend_reinvest"
    DIVIDEND_PAYOUT = "dividend_payout"


class MfSource(StrEnum):
    CAS = "cas"
    CSV = "csv"
    SEED = "seed"


class MfScheme(Base):
    """A mutual fund scheme, keyed by ISIN (what a CAS statement carries). Shared reference data
    (no RLS), filled from the AMFI NAV file and from imported statements."""

    __tablename__ = "mf_schemes"

    isin: Mapped[str] = mapped_column(String(12), primary_key=True)
    amfi_code: Mapped[str | None] = mapped_column(String(10), index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    amc: Mapped[str | None] = mapped_column(String(120))
    category: Mapped[str | None] = mapped_column(String(120))
    #: equity | debt | hybrid | gold | other (derived from the AMFI category)
    asset_class: Mapped[str] = mapped_column(String(10), nullable=False, default="other")
    plan: Mapped[str | None] = mapped_column(String(10))  # direct | regular
    #: total expense ratio, % a year (ADR-0021); None until loaded
    expense_ratio_pct: Mapped[Decimal | None] = mapped_column(Numeric(4, 2))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )


class MfSchemeHolding(Base):
    """A scheme's disclosed top holding and its weight (ADR-0021). Shared reference data."""

    __tablename__ = "mf_scheme_holdings"

    isin: Mapped[str] = mapped_column(
        ForeignKey("mf_schemes.isin", ondelete="CASCADE"), primary_key=True
    )
    holding: Mapped[str] = mapped_column(String(160), primary_key=True)
    sector: Mapped[str | None] = mapped_column(String(80))
    weight_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)

    __table_args__ = (CheckConstraint("weight_pct > 0 AND weight_pct <= 100", name="weight_range"),)


class MfNav(Base):
    """Net asset value per unit on a date. Shared reference data (no RLS)."""

    __tablename__ = "mf_navs"

    isin: Mapped[str] = mapped_column(
        ForeignKey("mf_schemes.isin", ondelete="CASCADE"), primary_key=True
    )
    nav_date: Mapped[date] = mapped_column(Date, primary_key=True)
    nav: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    source: Mapped[str] = mapped_column(String(10), nullable=False, default="amfi")

    __table_args__ = (CheckConstraint("nav > 0", name="positive_nav"),)


class MfTransaction(UUIDPk, Timestamped, Base):
    """One mutual fund transaction of a user. `units` is signed (+ in, - out); `amount` is the
    money that moved, always positive."""

    __tablename__ = "mf_transactions"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    isin: Mapped[str] = mapped_column(ForeignKey("mf_schemes.isin"), nullable=False)
    folio: Mapped[str] = mapped_column(String(40), nullable=False)
    txn_date: Mapped[date] = mapped_column(Date, nullable=False)
    txn_type: Mapped[MfTxnType] = mapped_column(_enum(MfTxnType, "mf_txn_type"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    units: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False)
    nav: Mapped[Decimal] = mapped_column(Numeric(16, 4), nullable=False)
    source: Mapped[MfSource] = mapped_column(_enum(MfSource, "mf_source"), nullable=False)
    import_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    scheme: Mapped[MfScheme] = relationship(lazy="joined")

    __table_args__ = (
        UniqueConstraint("user_id", "import_hash", name="uq_mf_transactions_user_import_hash"),
        Index("ix_mf_transactions_user_isin_date", "user_id", "isin", "txn_date"),
        CheckConstraint("amount >= 0", name="nonnegative_amount"),
        CheckConstraint("nav > 0", name="positive_nav"),
    )


# ----------------------------------------------------------------------------- tax saver (ADR-0019)


class TaxProfile(Base):
    """What FinPilot can't see in transactions, per financial year: gross salary, parents' age."""

    __tablename__ = "tax_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    fy: Mapped[str] = mapped_column(String(7), primary_key=True)
    annual_salary: Mapped[Decimal | None] = mapped_column(MONEY)
    parents_senior: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        CheckConstraint("annual_salary IS NULL OR annual_salary >= 0", name="nonnegative_salary"),
    )


class TaxEntry(UUIDPk, Timestamped, Base):
    """A deduction the user added by hand (kind ``manual``), or a detected one they ruled out
    (kind ``exclude``, keyed by ``source_key``)."""

    __tablename__ = "tax_entries"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    fy: Mapped[str] = mapped_column(String(7), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False)
    section: Mapped[str | None] = mapped_column(String(12))
    label: Mapped[str] = mapped_column(String(160), nullable=False)
    amount: Mapped[Decimal | None] = mapped_column(MONEY)
    source_key: Mapped[str | None] = mapped_column(String(80))

    __table_args__ = (
        Index("ix_tax_entries_user_fy", "user_id", "fy"),
        CheckConstraint("kind IN ('manual', 'exclude')", name="valid_kind"),
        CheckConstraint(
            "(kind = 'manual' AND section IS NOT NULL AND amount > 0) OR "
            "(kind = 'exclude' AND source_key IS NOT NULL)",
            name="shape",
        ),
    )


# ----------------------------------------------------------------------------- net worth


class NetWorthItem(UUIDPk, Timestamped, Base):
    """Something the user owns or owes outside mutual funds, valued as of a date (ADR-0020).
    ``amount`` is the value on ``as_of``; app.networth.valuation brings it up to today."""

    __tablename__ = "net_worth_items"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    side: Mapped[str] = mapped_column(String(10), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    as_of: Mapped[date] = mapped_column(Date, nullable=False)
    rate_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    emi: Mapped[Decimal | None] = mapped_column(MONEY)
    emi_day: Mapped[int | None] = mapped_column(Integer)  # day of month the EMI is debited
    account_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="SET NULL")
    )

    __table_args__ = (
        CheckConstraint("side IN ('asset', 'liability')", name="valid_side"),
        CheckConstraint("amount >= 0", name="nonnegative_amount"),
        CheckConstraint("rate_pct IS NULL OR (rate_pct >= 0 AND rate_pct <= 50)", name="rate"),
        CheckConstraint("emi IS NULL OR emi > 0", name="positive_emi"),
        CheckConstraint("emi_day IS NULL OR emi_day BETWEEN 1 AND 31", name="emi_day_range"),
    )


class NetWorthSnapshot(Base):
    """Net worth at a month end (or today, for the current month), kept for the trend line."""

    __tablename__ = "net_worth_snapshots"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    month: Mapped[str] = mapped_column(String(7), primary_key=True)
    assets: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    liabilities: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    source: Mapped[str] = mapped_column(String(10), nullable=False, default="live")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


# ----------------------------------------------------------------------------- documents / RAG


class Document(UUIDPk, Timestamped, Base):
    """User documents (`user_id` set) and the shared knowledge base (`user_id IS NULL`)."""

    __tablename__ = "documents"

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    doc_type: Mapped[str] = mapped_column(String(30), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    source_uri: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    mime_type: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    date_from: Mapped[date | None] = mapped_column(Date)
    date_to: Mapped[date | None] = mapped_column(Date)
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    flagged_injection: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (
        Index(
            "uq_documents_scope_hash",
            text("coalesce(user_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            "content_hash",
            unique=True,
        ),
    )


class Chunk(UUIDPk, Timestamped, Base):
    __tablename__ = "chunks"

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)
    doc_type: Mapped[str] = mapped_column(String(30), nullable=False)
    date_from: Mapped[date | None] = mapped_column(Date)
    date_to: Mapped[date | None] = mapped_column(Date)
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    tsv: Mapped[Any] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english', content)", persisted=True)
    )
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))

    __table_args__ = (
        Index("ix_chunks_tsv", "tsv", postgresql_using="gin"),
        Index(
            "ix_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )


# ----------------------------------------------------------------------------- memory / agents


class Memory(UUIDPk, Timestamped, Base):
    __tablename__ = "memories"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source_thread: Mapped[str | None] = mapped_column(String(100))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Thread(Timestamped, Base):
    """Chat threads; LangGraph checkpoints are keyed by `id`."""

    __tablename__ = "threads"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="New chat")
    last_active_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()"), nullable=False
    )
    memory_extracted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ActionProposal(UUIDPk, Timestamped, Base):
    __tablename__ = "action_proposals"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    thread_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    tool: Mapped[str] = mapped_column(String(60), nullable=False)
    args: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[ProposalStatus] = mapped_column(
        _enum(ProposalStatus, "proposal_status"), nullable=False, default=ProposalStatus.PENDING
    )
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LlmCall(UUIDPk, Timestamped, Base):
    __tablename__ = "llm_calls"

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    thread_id: Mapped[str | None] = mapped_column(String(64), index=True)
    request_id: Mapped[str | None] = mapped_column(String(64))
    task: Mapped[str] = mapped_column(String(40), nullable=False)
    agent: Mapped[str | None] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False, default=0)
    latency_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    cache_hit: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("ix_llm_calls_created", "created_at"),)


#: Tables protected by `user_id = current user` RLS (writes always own-only).
RLS_OWNED_TABLES = (
    "accounts",
    "transactions",
    "import_batches",
    "category_corrections",
    "budgets",
    "goals",
    "memories",
    "threads",
    "action_proposals",
    "mf_transactions",
    "tax_profiles",
    "tax_entries",
    "net_worth_items",
    "net_worth_snapshots",
    "goal_funds",
    "retirement_plans",
    "insurance_policies",
    "insurance_profiles",
)
#: Tables whose `user_id IS NULL` rows are shared, read-only reference data.
RLS_SHARED_TABLES = ("categories", "category_rules", "documents", "chunks")
#: `family_shares`: visible to its owner and its viewer; only the owner creates it (ADR-0026).
RLS_PAIR_TABLES = ("family_shares",)
#: `llm_calls`: rows readable by their owner; admin reporting uses the admin connection.
RLS_NULLABLE_OWNED = ("llm_calls",)
