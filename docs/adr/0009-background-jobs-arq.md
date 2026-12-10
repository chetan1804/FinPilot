# ADR-0009: ARQ on Redis for background jobs

- Status: Proposed
- Date: 2026-12-10

## Decision
ARQ (asyncio-native, Redis-backed) runs ingestion, embedding, categorization batches, memory extraction and scheduled anomaly scans (cron). Jobs are idempotent and keyed by content hash, and job status is exposed via `GET /jobs/{id}`.

## Alternatives considered
Celery: sync-first and heavier. Dramatiq: fine, but less natural with async SQLAlchemy.
