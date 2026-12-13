# ADR-0023: Retirement planner: corpus from today's spending, counting EPF, PPF, NPS and funds

- Status: Accepted
- Date: 2026-12-13

## Context

"How much do I need to retire, and am I on track?" is the biggest goal most people have. It is
also the one a generic goal (ADR-0022) handles worst, for three reasons:
- The target is not a fixed amount but a stream of expenses that keeps rising with inflation
  after retirement.
- The money set aside for it sits largely in EPF, PPF and NPS, not in mutual funds.
- The realistic questions are comparisons: retire at 55 or 60, spend ₹60k or ₹80k a month.

NetFinMantra already knows most of the inputs: spending (transactions), EPF, PPF and NPS (net
worth, ADR-0020), and funds and SIPs (ADR-0017).

## Decision

1. **One plan per user** (`retirement_plans`, migration 0012, RLS). It holds:
   - birth year, retirement age and life expectancy;
   - living costs, optional;
   - inflation, return before retiring and return after;
   - a yearly SIP step-up and a monthly EPF/NPS contribution;
   - the funds counted toward retirement.

   A fund already linked to a goal can't also count here, so nothing is counted twice.
2. **Living costs default to real spending:** the average debit spending over the last 6 full
   months. EMIs are left out (loans are expected to be paid off by retirement), and so are
   transfers and investments. The user can enter a figure instead.
3. **Maths in `app/sim/retirement.py`**, pure, with the same conventions as the goal planner:
   - **Corpus needed:** the present value, at retirement, of monthly withdrawals that rise
     with inflation until life expectancy, discounted at the post-retirement return. A test
     checks that this corpus lasts exactly that long.
   - **Savings counted:** each asset grows at its own rate until retirement. EPF and PPF use
     their interest rate from net worth; NPS and funds use the pre-retirement return. The SIP
     (active SIPs into retirement funds plus the contribution) grows with the step-up.
   - **Required SIP:** sized for the gap left after the assets grow.
   - **How long the money lasts:** withdrawals from the projected corpus, as an age (capped
     at 100).
   - **Status:** covered, on track, close (90% or more), behind, or already at retirement age.
4. **Retirement-age options:** five years earlier and later, each with its corpus and required
   SIP. The API (`GET /retirement?retire_age=`) and the tool (`retire_age`, `monthly_expenses`)
   can try another age or budget without saving it.
5. **Surfaces.**
   - **API:** `GET /retirement`, `PUT /retirement`.
   - **Chat:** a `retirement_status` tool for the planner specialist, with a code-written
     headline. Prompts: `planner/system.v3`, `route.v10` (retirement questions go to the
     planner), `plan.v9`.
   - **Web:** a page at `/retirement` with:
     - tiles in crore and lakh;
     - a progress bar;
     - buttons to try another retirement age;
     - what counts toward the corpus;
     - an editor for the plan.

     If there is no plan yet, it shows a setup form with the spending estimate.
6. **Demo data.** Asha (born 1992) plans to retire at 58. Her EPF and PPF, her ELSS fund and a
   ₹9,600 monthly EPF contribution count toward it. She is behind (31.5%), and her money lasts
   to about age 66. Rohan has no plan, which shows the setup state.

## Consequences

- The answer to "can I retire at 55?" uses the user's own spending and savings, with every
  assumption stated alongside the figures. NetFinMantra never names a product.
- **Simplifications:**
  - one inflation rate before and after retirement;
  - contributions grow at the pre-retirement return, even into EPF;
  - no tax, pension or annuity income;
  - no lump-sum needs at retirement.

  Each could become a field later.
- Spending-based living costs include today's rent and children's costs. Users can enter a
  figure when their retired life will cost differently.
- **Answer wording.** The local 7B model sometimes paraphrases instead of quoting the headline.
  In a live check it called the total required SIP "additional" and labelled SIPs at other
  ages as expenses. The numbers stay correct (numeric grounding passes); the wording in the
  card and the page is exact.

