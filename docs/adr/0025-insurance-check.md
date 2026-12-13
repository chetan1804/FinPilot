# ADR-0025: Insurance check: life cover from income, loans and savings, and health cover against a target

- Status: Accepted
- Date: 2026-12-13

## Context

The two insurance questions that matter most to a household are:
- Would my family manage without my income?
- Would a hospital stay wipe out our savings?

Answering them needs income, loans and savings, and NetFinMantra already has all three:
- income from the Tax page (ADR-0019);
- loans and savings from net worth and the portfolio (ADR-0020, ADR-0017).

Premiums also show up in bank transactions; the tax saver already recognises LIC and health
insurers. What NetFinMantra did not know is the cover itself.

## Decision

1. **Store policies and a small profile** (migration 0014, both with owner RLS).
   - **`insurance_policies`:**
     - kind: term, health, other life (endowment, ULIP, money-back) or personal accident;
     - name, cover and premium, with its frequency and next due date;
     - whether it is group cover through an employer.
   - **`insurance_profiles`:**
     - annual income (optional, otherwise taken from the Tax page);
     - the number of dependents;
     - the years of income to replace (10 by default);
     - a health cover target (₹10 lakh by default).
2. **Life cover need** uses the income-replacement rule of thumb:
   **years × income + loans − savings**, never below zero.
   - Savings means bank, FD, PPF, EPF, NPS, stocks and mutual funds. Gold, property and other
     assets don't count, because a family can't easily draw on them.
   - Term and other life policies count at their sum assured. Accident cover pays only on
     accidental death, so it doesn't count.
   - With no dependents and no loans, nobody relies on the income, so the status is "not
     needed now".
   - **Statuses:** enough, close (75% or more), short, none, not needed, or "add your
     income".
3. **Health cover** is compared with the target. Employer cover counts, but if it is all the
   user has, the check says so: it ends with the job, often when new cover is hardest to buy.
4. **Premiums found in the bank.** Debits from the last 13 months that match the tax saver's
   health or life insurer patterns, or the Insurance category, are listed when they match no
   policy's premium (within 3%). One click opens the add form, prefilled. NetFinMantra can't see
   the cover from a bank line, so the user enters it.
5. **Premiums appear in upcoming payments** (ADR-0024) for policies with a due date, unless
   a recurring insurance debit with the same amount is already in the bank. A past due date
   rolls forward by the premium's frequency.
6. **No products.**
   - The check states cover, need and gap. The tool returns no product data, and the planner
     prompt forbids naming an insurer or a plan to buy.
   - The investment-advice guardrail is tuned for securities and doesn't reliably catch "which
     insurance plan should I buy". The prompt rule is the protection there; a guardrail rule
     for insurance products could follow.
   - It notes that endowment and ULIP plans often cover far less than they cost; that is a
     fact about the policy, not a recommendation.
7. **Surfaces.**
   - **API:** `GET /insurance`, `PUT /insurance/profile`, and `POST`, `PUT` and `DELETE` on
     `/insurance/policies`.
   - **Chat:** an `insurance_check` tool for the planner, with a code-written headline.
     Prompts: `planner/system.v4`, `route.v12` (is my cover enough → planner), `plan.v11`.
   - **Web:** a page at `/insurance` with:
     - tiles;
     - the life cover sum, shown line by line;
     - health cover by source;
     - policies, which can be edited;
     - "found in your bank";
     - the user's details.
8. **Demo data.** Asha has two dependents, a ₹1 Cr term plan (₹1,150 a month) and ₹5 lakh of
   employer health cover. She is short on both. Her LIC premium is left unadded, so it shows
   as found. Rohan has no policies and no profile, which shows the defaults.

## Consequences

- "Is my cover enough?" gets a worked answer from the user's own numbers, with the method
  shown alongside it.
- **Rules of thumb, stated as such.**
  - The multiple is the user's choice.
  - Inflation, children's future costs and a spouse's income aren't modelled. A
    needs-based calculation could replace the multiple later.
  - The health target is a single figure: no city, age or family size scaling.
- Suggestions match on premium amount alone. A policy whose premium changed by more than 3%
  shows up again as found until it is edited.
- **Answer wording.** In a live check the local 7B model:
  - routed the question correctly and quoted the gap and shares right;
  - once wrote the ₹1,00,00,000 cover as ₹10,00,000.

  Numeric grounding didn't catch it, because ₹10,00,000 is also the health target. The card
  beside the answer shows the right figure. Grounding that checks each number's role, not
  just its presence, would catch this, and applies to every tool.

