# ADR-0019: Tax saver: deductions from your own records, old vs new regime in code

- Status: Accepted
- Date: 2026-12-12

## Context

After capital gains (ADR-0018), the next tax question every salaried Indian asks is about the
whole year:
- "How much of my 80C is left before March?"
- "Old or new regime for me?"

Most tax-saving payments already show up in NetFinMantra:
- LIC and health insurance premiums, PPF and NPS deposits, and tuition fees in bank
  transactions;
- ELSS purchases in the fund transactions.

What NetFinMantra can't see is gross salary (the bank shows take-home pay), EPF, and home-loan
interest and principal.

The new regime changed in Budget 2025 (nil tax up to ₹12 lakh of taxable income) and is now the
default. The old regime still wins for some people with large deductions. The arithmetic is
fiddly (87A rebate, marginal relief, caps per section, cess), and small models get it wrong.

## Decision

1. **Rules in code, in `app/taxes/income.py`, as pure functions.**
   - New regime slabs per year: FY 2024-25 and FY 2025-26 on. FY 2026-27 assumes the FY 2025-26
     rules, and the API says so.
   - Old regime slabs for under-60s and the standard deductions: ₹75,000 new, ₹50,000 old.
   - The 87A rebate with marginal relief in the new regime, and 4% cess.
   - Section caps under the old regime: 80C ₹1.5 lakh, 80CCD(1B) ₹50,000, 80D ₹25,000 for self,
     ₹25,000 or ₹50,000 for parents, 80TTA ₹10,000, 24(b) ₹2 lakh.
   - `compare()` returns both regimes, which is cheaper and by how much. It also returns the
     **break-even deductions**: how much the old regime would need to match the new one, found
     by bisection, or None when even the maximum allowed is not enough.
2. **Detection, not data entry** (`app/taxes/deductions.py`).
   - Bank debits are matched on their description: insurers, PPF, Sukanya, NPS CRAs, school
     fees.
   - ELSS comes from fund transactions. The broker's SIP debit is never counted, because it
     also buys non-ELSS funds.
   - Savings interest credits feed 80TTA and other income.
   - Salary is estimated from salary credits (average a month × 12). The page says this is
     take-home pay and asks for the gross.
3. **Storage** (migration 0008, owner RLS):
   - `tax_profiles`: gross salary and whether parents are senior citizens, per year;
   - `tax_entries`: manual deductions (EPF, home loan) and *exclusions*. An exclusion records a
     detected item the user ruled out, keyed by its source, so detection keeps running and the
     choice sticks.
4. **Surfaces.**
   - API: `GET /tax-saver`, `PUT /tax-saver/profile`, `POST` and `DELETE /tax-saver/entries`,
     `POST` and `DELETE /tax-saver/exclusions`.
   - A new `tax` specialist and route (`tax/system.v1`, `supervisor/route.v6`,
     `orchestrator/plan.v5`), with these tools:
     - `tax_saver_status` and `compare_regimes`, a what-if that saves nothing;
     - `set_tax_salary` and `add_tax_deduction`, write tools that only propose; the user
       approves first (ADR-0006);
     - `capital_gains`, shared with the portfolio specialist.
   - Read tools return a **headline written in code** (80C used and left, days left, both
     regimes, the saving). The specialist starts with it word for word: ADR-0018 showed that the
     local 7B model mangles numbers it composes itself.
   - The Tax page gets a tax saver section: 80C and other section progress, detected and manual
     items with rule-out and restore, a salary form, the regime comparison and a year picker.
5. **Guardrails.** Questions about the user's own tax score 0 on the advice heuristics.
   "Which ELSS should I buy" still reaches the classifier and is blocked. The specialist prompt
   forbids naming products.
6. **Eval label change.** "Old vs new tax regime - which is better for me?" moved from the
   knowledge route to tax. NetFinMantra can now answer it from the user's own numbers. General
   questions ("how is LTCG taxed", "what is 80D") stay with knowledge.

## Consequences

- The demo user Asha sees a real comparison: a salary estimated from take-home credits, the
  seeded EPF entry (₹86,400 under 80C), and the new regime about ₹1.67 lakh cheaper. Last year
  shows the detected ELSS (₹50,000) and LIC premium (₹23,560).
- **Not modelled**, and stated in the API notes and on the page:
  - surcharge;
  - HRA exemption (it needs basic pay and HRA from the payslip);
  - employer NPS under 80CCD(2);
  - senior-citizen slabs;
  - capital gains in the regime comparison (taxed the same in both);
  - Budget 2026 changes.
- Detection is pattern-based. A premium paid by card under an unfamiliar name is missed: the user
  adds it by hand. A false match is ruled out with one click.
- When rules change, `income.py` gets a new slab table keyed by year, plus tests at the boundary
  amounts.
- **Routing:** route accuracy is 0.90 on 60 cases (gate 0.875), down from 0.9286 on 56.
  - The new tax route takes "How much tax will I pay on the funds I redeemed in 2025-26?",
    which belongs to portfolio. The answer is still right: the tax specialist has
    `capital_gains`.
  - The other misses are the 3B router's run-to-run noise on older cases.
  - Not fixed with an example that copies the eval wording.
