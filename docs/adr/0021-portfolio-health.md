# ADR-0021: Portfolio health check: costs, regular vs direct, overlap, concentration

- Status: Accepted
- Date: 2026-12-13

## Context

People pile up funds over the years and lose track of three things:
- what they pay in expense ratios;
- whether some funds are regular plans, which carry a distributor commission that the same
  fund's direct plan doesn't;
- whether their funds hold the same companies.

All three can be computed from data the user already gave NetFinMantra (holdings, ADR-0017) plus two
pieces of public, per-scheme data: the total expense ratio (TER), and each fund's disclosed
portfolio. AMCs publish both monthly.

A health check must not drift into advice. "Your regular plan costs ₹1,403 a year more than the
same fund's direct plan" is arithmetic. "Switch to direct" is a recommendation, and switching is
a sale with tax and exit loads.

## Decision

1. **Reference data.** Both are shared like `mf_schemes` and `mf_navs`, so no RLS.
   - `mf_schemes.expense_ratio_pct`.
   - A new `mf_scheme_holdings` table: holding, sector, weight and disclosure date per scheme.
     A new disclosure replaces the old one.
   - Loaded by `python -m app.scripts.load_fund_data --expense-ratios … --holdings …` from CSVs,
     or by the seed for the synthetic demo schemes.
   - The seed adds a regular and a direct plan of a demo mid cap fund. The second persona,
     Rohan, holds the regular one.
2. **Maths in `app/portfolio/health.py`**, as pure functions:
   - **Overlap of two funds:** the sum over shared holdings of the smaller weight, on disclosed
     top holdings, so it is a lower bound.
   - **Look-through exposure:** each stock's rupee value across the **equity and hybrid** funds.
     Bonds and gold aren't stock concentration.
   - **Regular vs direct:** the twin is found by name (Regular → Direct). The cost is the TER
     gap on today's value, plus the difference after 10 years at an assumed gross return by
     asset class (equity 12%). The projection is labelled an assumption, not a forecast.
   - **Other figures:** the value-weighted TER, and categories with more than one equity fund.
3. **Findings in plain facts:**
   - regular plans with what they cost;
   - fund pairs overlapping 25% or more (a warning at 40%);
   - any stock at 8% or more of the equity funds;
   - several funds in one category;
   - otherwise "Nothing stands out".

   Every regular-plan finding says that moving across is a redemption with capital gains tax and
   any exit load. There is no score: a single number would be arbitrary and look like a verdict.
4. **Surfaces.**
   - **API:** `GET /portfolio/health`.
   - **Chat:** a `portfolio_health` tool for the portfolio specialist, with a headline written in
     code (`portfolio/system.v4`, `route.v8`, `plan.v7`). The prompt forbids telling the user to
     switch, exit or keep a fund. "Should I switch my regular plan to direct?" still reaches the
     advice classifier, scoring 0.5 on the heuristics.
   - **Web:** a page at `/portfolio/health`, linked from Portfolio, with:
     - findings;
     - an overlap list;
     - the biggest stocks across funds, with a sector split;
     - what each fund costs, and the regular-plan cost.

## Consequences

- **Demo:** Asha sees her flexi cap and ELSS funds overlapping 41% and one stock at about 9%
  through three funds. Rohan sees his regular plan costing about ₹1,400 a year, around ₹35,500
  over 10 years.
- **Real users** get findings only for schemes whose data has been loaded. The page notes funds
  without a TER or holdings. Keeping the data fresh means running the loader monthly; it isn't
  automated yet.
- **Twin matching by name** can miss schemes whose plans are named differently. A missed twin
  only hides a finding; it never invents one.
- **Answer tone.** The local 7B model sometimes ends a health answer with a soft line such as
  "you might consider reducing costs", even though the prompt says not to. The figures and
  caveats come from code, so that line is the only part not controlled. A leading "Headline:"
  label is removed in `finalize`.
