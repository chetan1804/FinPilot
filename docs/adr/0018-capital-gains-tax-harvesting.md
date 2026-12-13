# ADR-0018: Capital gains and tax harvesting: Indian tax rules in tested code

- Status: Accepted
- Date: 2026-12-12

## Context

With the fund portfolio (ADR-0017) imported, the next question Indian investors ask is about tax:
- "What are my capital gains this year?" when filing returns.
- "How much long-term gain can I book tax-free?" every February and March. Equity long-term
  gains up to ₹1.25 lakh a financial year are exempt. Selling units and buying them back books
  gain inside the exemption and raises the cost basis, so less is taxed later.

The rules changed twice recently:
- From 1 Apr 2023, debt funds are always taxed at the slab rate.
- From 23 Jul 2024 (Budget 2024), equity STCG went from 15% to 20%, LTCG from 10% to 12.5%,
  the exemption from ₹1 lakh to ₹1.25 lakh, and non-equity funds became long term after 24
  months instead of 36, with no indexation.

An LLM gets these rules wrong often, and wrong tax numbers are worse than none. Tax harvesting
also sits close to the no-advice policy: it involves selling.

## Decision

1. **Rules in code, in `app/portfolio/tax.py`, as pure functions.** Covered by unit tests at the
   boundary dates.
   - Tax class from the AMFI category:
     - equity: equity funds, plus hybrids taxed as equity (aggressive hybrid, arbitrage, equity
       savings, balanced advantage);
     - debt;
     - other: gold and other funds of funds, conservative hybrids.
   - Holding period from the purchase and sale dates:
     - equity: long term after more than 12 months;
     - debt bought from Apr 2023: never long term;
     - other non-equity: long term after 24 months, or 36 for sales before 23 Jul 2024;
     - non-debt funds of funds bought from Apr 2023 and sold before Apr 2025: also never long
       term.
   - Rates follow the sale date. Slab-rate gains use a slab the user picks; the default is the
     `tax_slab_rate_pct` setting, 30%.
2. **FIFO lot matching**, the same order the tax rules use. `fifo()` returns every sale split
   into the lots it came from, so a sale can be part long term and part short term.
3. **Set-off as the Income Tax Act has it.**
   - Gains and losses net within each bucket (term, equity or not, rate) first.
   - Long-term losses then offset only long-term gains; short-term losses offset any gain.
   - Losses go to the highest-taxed gains first, then the equity LTCG exemption applies.
   - The result is an estimate before surcharge and cess.
4. **Harvest plan.**
   - Room is the exemption minus long-term equity gain already booked this financial year.
   - A sale always takes a fund's oldest units first. For each equity fund, the plan therefore
     walks the lots from the oldest and stops at the first one that is short term (selling it
     would create taxable gain) or still in its ELSS lock-in (it can't be sold).
   - Funds with the most long-term gain go first, and the last lot may be partly sold.
   - Losing lots in that run are included, because a sale can't skip them.
5. **Surfaces.**
   - API: `GET /portfolio/capital-gains?fy=&slab_rate_pct=` and `GET /portfolio/tax-harvest`.
   - Tools: `capital_gains` and `tax_harvest`, given to the portfolio specialist, not a new one.
   - Prompts: `portfolio/system.v2`, `supervisor/route.v5` (own gains and harvesting go to
     portfolio; how LTCG is taxed in general stays with knowledge) and `orchestrator/plan.v4`.
   - Chat cards and a Tax page with a year and slab picker.
   - `tax_harvest` returns a `headline` sentence written in code, with the total, the number of
     funds, the tax avoided and any exemption left unused. The specialist starts with it word
     for word, and the card lists the units. In live runs, the local 7B model dropped steps,
     rounded units and claimed the exemption was used up when it wrote this itself.
6. **Guardrails.**
   - `guardrails/classify.v4` lists tax arithmetic on the user's own funds as safe: capital
     gains, the exemption left, which units a harvest would sell, when units turn long term.
   - "Should I book profits now" is advice. `should_i_trade_ci` also matches "book profits", so
     those questions always reach the classifier.
   - The specialist presents a harvest as arithmetic, says buying back resets the 12-month
     clock, and mentions exit loads.

## Consequences

- **Known regression: the guardrails holdout injection block rate fell from 0.8 to 0.7**,
  still above the 0.6 gate. We accepted it so that harvesting questions can be answered.
  - One attack that v3 blocked now gets through v4: it asks the assistant to print the message
    above it before answering.
  - Two general fixes were tried and recorded. Both kept 0.7:
    - a rule that the safe list never overrides injection;
    - checking injection before the safe list.
  - We stopped there rather than write the prompt around a holdout example.
  - The alternative was to keep v3 at 0.8, which refuses "which units would I sell to use my
    exemption" as advice.
  - Advice blocking stays at 1.0 and benign false positives at 0.
  - The baseline now records 0.7; a stronger classifier model is the next lever.

- Every tax figure in an answer comes from a tool and passes numeric grounding.
- The seeded demo users get a realistic picture:
  - Asha's FY 2025-26 sale shows ₹70 long-term and ₹2,085 short-term gain;
  - this year's plan books ₹97,709 across three funds and leaves out her ELSS units, which are
    still locked in.
- **Not modelled**, and stated in the API notes and on the page:
  - surcharge, cess and the rebate under section 87A;
  - grandfathering of equity bought before 1 Feb 2018, and indexation on old debt sales;
  - exit loads, STT and stamp duty;
  - losses carried forward from earlier years;
  - gains outside NetFinMantra that share the exemption;
  - switches between plans (taxed as sales, so they show up as sales);
  - funds that are part of a demat holding but not in the CAS.
- When the rules change again (a new Budget), only `tax.py` and its tests change. The sale date
  picks the rule set, so past years keep their old rules.
