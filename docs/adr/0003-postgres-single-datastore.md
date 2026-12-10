# ADR-0003: Postgres 16 + pgvector as the single datastore (OLTP, vectors, FTS, checkpoints)

- Status: Proposed
- Date: 2026-12-10

## Context
We need relational data, vectors, full-text search, agent checkpoints and RLS, all scoped per user.

## Decision
Use one Postgres 16 with `pgvector` (HNSW, cosine) and built-in `tsvector` FTS. LangGraph checkpoints live in the same cluster in a `langgraph` schema. Redis is used only for ephemeral data: cache, rate limits and the job queue.

## Consequences
+ RLS applies uniformly to vectors and rows, with no second authz system for a vector DB.
+ Hybrid search is one SQL query (RRF in a CTE).
+ Cloud SQL and RDS both support pgvector.
− Postgres FTS isn't true BM25. `ts_rank_cd` is "BM25-style" and good enough at personal-data scale. If KB relevance evals show a gap, ParadeDB `pg_search` is a drop-in upgrade.

## Alternatives considered
Qdrant/Weaviate/Pinecone: one more service, separate authz, and no real benefit at this scale.
