# ADR-0006: Hybrid retrieval (pgvector + FTS) with RRF, multi-query rewriting and cross-encoder reranking

- Status: Proposed
- Date: 2026-12-10

## Decision
- Multi-query rewrite (3 variants, router model) → per variant: vector top-20 + FTS top-20, with metadata filters → RRF (k=60) → rerank the top-30 with `BAAI/bge-reranker-v2-m3` (sentence-transformers CrossEncoder, CPU), or Cohere Rerank if configured → top-6 to the prompt with chunk IDs.
- Semantic chunking with a token ceiling of 512 and overlap only at hard splits.
- The reranker runs in the worker/api process with the model downloaded at image build time (cached layer). It is optional: if disabled, results are RRF-only and the eval reports both.

## Consequences
+ Each stage can be ablated in evals (vector-only vs hybrid vs +rerank), which makes a good README table.
− Reranker adds ~1 GB to the image and ~150–400 ms CPU latency.
