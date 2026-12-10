"""Idempotent bank CSV import: parse -> dedup insert -> categorise."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationFailedError
from app.db.models import CategorySource, ImportBatch, TxnSource
from app.ingest.bank_csv import CsvFormatError, parse_csv
from app.llm.budget import CallContext
from app.llm.gateway import LLMGateway, LLMUnavailableError
from app.repositories.finance import ImportBatchRepository, TransactionRepository
from app.repositories.users import UserRepository
from app.services.categorization import CategorizationService
from app.services.finance import FinanceService

MAX_ROWS = 20_000
INLINE_CATEGORIZE_LIMIT = 400


@dataclass
class ImportSummary:
    batch_id: uuid.UUID
    mapper: str
    rows_total: int
    rows_imported: int
    rows_duplicate: int
    rows_invalid: int
    errors: list[dict[str, object]]
    inserted_ids: list[uuid.UUID]
    categorized: dict[str, int]
    categorization_deferred: bool


class ImportService:
    def __init__(
        self, session: AsyncSession, user_id: uuid.UUID, gateway: LLMGateway | None
    ) -> None:
        self.s = session
        self.user_id = user_id
        self.gateway = gateway

    async def import_csv(
        self,
        content: bytes,
        filename: str,
        account_id: uuid.UUID,
        mapper: str | None = None,
        ctx: CallContext | None = None,
        categorize_inline: bool = True,
    ) -> ImportSummary:
        account = await FinanceService(self.s, self.user_id).get_account(account_id)
        try:
            parsed = parse_csv(content, mapper)
        except CsvFormatError as exc:
            raise ValidationFailedError(str(exc), code="unsupported_csv") from exc
        if len(parsed.rows) > MAX_ROWS:
            raise ValidationFailedError(f"file has more than {MAX_ROWS} rows; split it")

        batch = await ImportBatchRepository(self.s).add(
            ImportBatch(
                user_id=self.user_id,
                account_id=account.id,
                filename=filename[:255],
                mapper=parsed.mapper,
                rows_total=len(parsed.rows) + len(parsed.errors),
                errors=parsed.errors[:100],
            )
        )
        rows = [
            {
                "user_id": self.user_id,
                "account_id": account.id,
                "posted_at": r.posted_at,
                "amount": r.amount,
                "currency": account.currency,
                "description_raw": r.description,
                "merchant_norm": r.merchant_norm,
                "category_source": CategorySource.NONE,
                "source": TxnSource.CSV,
                "import_batch_id": batch.id,
                "import_hash": r.import_hash(str(self.user_id), str(account.id)),
            }
            for r in parsed.rows
        ]
        inserted = await TransactionRepository(self.s).bulk_insert_ignore_duplicates(rows)
        batch.rows_imported = len(inserted)
        batch.rows_skipped = len(parsed.rows) - len(inserted)
        if inserted:
            await UserRepository(self.s).bump_data_version(self.user_id)

        counts = {"rule": 0, "knn": 0, "llm": 0, "none": 0}
        deferred = not categorize_inline or len(inserted) > INLINE_CATEGORIZE_LIMIT
        if inserted and not deferred:
            svc = CategorizationService(self.s, self.user_id, self.gateway, ctx)
            try:
                decisions = await svc.categorize_transactions(inserted)
            except LLMUnavailableError:
                decisions = await CategorizationService(
                    self.s, self.user_id, None, ctx
                ).categorize_transactions(inserted)
            for d in decisions:
                key = d.source.value if d.source.value in counts else "none"
                counts[key] += 1
        return ImportSummary(
            batch.id,
            parsed.mapper,
            batch.rows_total,
            len(inserted),
            batch.rows_skipped,
            len(parsed.errors),
            parsed.errors[:20],
            inserted,
            counts,
            deferred and bool(inserted),
        )
