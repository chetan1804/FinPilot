# ADR-0011: Evaluation — SQL-derived golden answers, replayed LLM calls in CI, threshold gating

- Status: Proposed
- Date: 2026-12-10

## Decision
- **Seed data** is generated deterministically (seed=42) for 2 demo users over 12 months, with planted signals: subscriptions with a price hike, a duplicate charge, an unusual spike month, and salary credits.
- **Golden answers** for Q&A are computed by reference SQL stored alongside each case, so they can't drift from the data. Text answers are scored by numeric exact match (with tolerance) + LLM-judge rubric. Tool-selection accuracy compares expected tool sets.
- **Receipts:** 20+ synthetic receipt images/PDFs rendered from known ground-truth JSON (varied layouts, fonts, rotation, noise), scored per field.
- **RAG:** RAGAS faithfulness, context precision and context recall on KB + user-document questions.
- **Guardrails:** injection corpus (direct + embedded in uploaded docs), PII corpus, advice-refusal corpus → block rate / false-positive rate.
- **Determinism:** `llm-replay-cli` cassettes are recorded from a pinned profile and committed. CI runs in replay mode. A manual/scheduled `eval-live` workflow re-records and opens a PR with new baselines.
- **Prompt regression:** each prompt has a `*.promptcheck.yaml` run by `promptcheck-cli`.
- `evals/thresholds.yaml` gates CI. `make eval` writes `evals/results/<timestamp>.json` and prints a delta table vs `evals/baselines/latest.json`.
- Resume bullets cite numbers only from committed eval results.

## Consequences
− Synthetic data inflates accuracy relative to real bank data. `docs/EVALS.md` states this plainly.
