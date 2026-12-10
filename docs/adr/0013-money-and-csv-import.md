# ADR-0013: Decimal money, INR default, idempotent CSV import with configurable bank mappers

- Status: Proposed
- Date: 2026-12-10

## Decision
- `Decimal`/`NUMERIC(14,2)` everywhere. Currency stored per transaction, with an FX table for base-currency aggregation.
- Bank formats are declared in `config/bank_mappers/*.yaml` (HDFC-, ICICI-, SBI-like): header detection, date formats (`%d/%m/%y`, `%d-%b-%Y`…), debit/credit columns vs signed amount, narration column, and skip rows. Auto-detect by header signature, with manual override.
- `import_hash = sha256(user_id, account_id, posted_date, amount, normalized_narration, occurrence_index)`. The occurrence index keeps genuine same-day identical transactions while re-imports stay idempotent (unique constraint + `ON CONFLICT DO NOTHING`).
