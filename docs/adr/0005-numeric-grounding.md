# ADR-0005: Deterministic numeric grounding of final answers

- Status: Accepted (implemented in `backend/app/agents/grounding.py`)
- Date: 2026-12-10

## Context
LLMs hallucinate and mis-compute numbers, and in a finance product a wrong number is the worst failure.

## Decision
- Each turn keeps a **ledger** of every numeric value in tool outputs (with its path, e.g. `compare_periods.result.delta_pct`).
- After generation, extract all numbers from the answer (currency, percentages, counts, dates excluded by pattern). Normalize Indian formats such as ₹1,23,456.70, "1.2 lakh" and "3.4k".
- A number is grounded if it matches a ledger value within rounding tolerance (displayed precision), or is derivable by a **whitelisted** computation over at most 2 ledger values: difference, ratio, percent change, sum, or rounding. Small integers ≤ 12 used as counts or months are allowed only when they appear in the question or the ledger.
- On failure, regenerate once with the ungrounded numbers listed. On a second failure, answer with the tool's structured output rendered as a table and an explicit note. The `grounded` flag is emitted in the `done` event and tracked as a metric.

## Consequences
+ Measurable "% grounded answers" metric.
− Some false positives on phrasing ("top 3 merchants"). Handled by the question/ledger allowance and tracked in evals.

## Implementation notes (Phase 4)
These differ from the original proposal; the code is the source of truth:
- Bare integers ≤ 12 with no currency sign, decimals or percent sign are always skipped as counting words ("top 3"). Requiring them to appear in the question proved too brittle with paraphrasing models. Every amount (₹/Rs/INR/k/lakh/crore) and every percentage is always checked.
- Calendar dates, `YYYY-MM`, month names with days and years are removed before extraction. Digits glued to identifiers (`txn_42`, `v2`) are ignored.
- Derivations: direct match, absolute value, |a − b|, a + b, a / b × 100 and (a − b) / b × 100 over pairs of ledger values (numpy, capped at 600 values), with tolerance equal to half a unit of the displayed precision, so rounding is accepted.
- Fallback after the single rewrite: sentences containing unverified numbers are **removed**, keeping the answer's line and list layout. If nothing meaningful is left, a fixed "couldn't verify" message is shown; the tool results are already on screen as generative-UI cards. So an unverified number never reaches the user, and `grounding.stripped` records that it happened.
- Because the answer must pass this check before display, answer tokens are released to the client **after** verification (agent events such as tool calls and results stream live). The trade-off is first-token latency for correctness.
