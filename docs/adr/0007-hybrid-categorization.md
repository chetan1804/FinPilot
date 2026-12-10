# ADR-0007: Hybrid transaction categorization — rules → kNN → LLM fallback

- Status: Proposed
- Date: 2026-12-10

## Decision
1. **Rules:** normalized-merchant regex/keyword table (system rules + user rules auto-derived from repeated corrections). Confidence 1.0.
2. **kNN:** embedding of `merchant_norm + description` against the user's labelled transactions (user corrections weighted ×3). k=5 with distance-weighted voting. Accept if vote share ≥ 0.6 and nearest distance ≤ threshold.
3. **LLM:** structured output `{category, confidence, reason}`, with few-shot examples retrieved from this user's most similar corrections and the category list constrained by an enum.
- Each transaction stores `category_source` + `category_confidence`. The eval reports accuracy per stage and overall, plus the % of transactions reaching the LLM (a cost proxy).
- A user correction writes `category_corrections` and immediately affects kNN, so learning needs no retraining.
