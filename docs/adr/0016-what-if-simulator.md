# ADR-0016: What-if simulator — deterministic projections, the LLM only explains

- Status: Accepted
- Date: 2026-12-11

## Context

Users ask forward-looking questions that ledger analytics can't answer: "prepay 2 lakh on my
home loan or put it in SIPs?", "what will a 10k SIP become in 15 years?". No mainstream Indian
money app answers them with the user's own numbers and assumptions shown.

These questions also brush against the no-investment-advice policy. "Should I invest in mutual
funds or prepay my loan?" matched the generic `should_i_trade` rule and was blocked.

## Decision

1. **The maths is plain Python, not the model.** `app/sim/projections.py` holds pure,
   dependency-free functions: EMI, amortisation, prepay-vs-invest and SIP with step-up. Unit tests
   pin them, including cash conservation (both options spend the same EMI budget every month),
   reduce-tenure vs reduce-EMI, and the breakeven return.
   - Projections use float, because they need fractional powers. Results are rounded to whole
     rupees at the tool boundary. Ledger money stays `Decimal`.
2. **Fair comparison.** Each month both paths spend exactly the current EMI. In the prepay path,
   EMIs that are no longer needed once the loan closes early, or the EMI reduction, are invested
   at the same assumed return. Net worth is investments minus the loan still owed.
   - The headline number is the **breakeven return**: the annual return at which both paths end
     equal. It equals the loan's effective annual rate, and it is what a user can actually judge.
3. **A `simulator` specialist and route.**
   - Tools: `simulate_prepay_vs_invest`, `project_sip`, `monthly_cash_flow` (the user's real
     income and surplus) and `find_subscriptions`.
   - New prompt versions: `supervisor/route.v3`, `orchestrator/plan.v2`, `simulator/system.v1`.
   - The prompt forbids recommending ("you should"). The answer shows both outcomes, the
     breakeven and the assumptions.
4. **Assumptions are arguments and are echoed back.** They include return, horizon, inflation and
   mode, with notes on what isn't modelled (capital-gains tax, the 24(b) deduction). Every number
   in the answer therefore traces to a tool result, so numeric grounding (ADR-0005) still applies.
5. **Indian amounts are parsed, not converted by the model.**
   - In live testing qwen2.5 7B turned "30 lakh" into 3 crore.
   - Amount fields (`InrAmount`, `app/core/money.py`) accept "30 lakh", "2L", "1.5 crore" and
     "₹2,00,000", and convert them exactly. The prompt tells the model to pass the user's words.
   - The loan tenure is a single `remaining_years` field. Offering months as an alternative led
     the model to drop it.
6. **Interactive card, same engine.**
   - The tool's UI payload is `what_if`. The chat renders it as a card with the chart and with
     sliders for return, horizon, lump sum and mode.
   - Moving a slider calls `POST /simulate/prepay-vs-invest`. That runs the same builder without
     an LLM, so exploring assumptions is instant and free.
   - `/what-if` is a standalone page with editable loan inputs.
7. **Guardrail carve-out, narrowly.**
   - When the question weighs paying down a loan or EMI against investing, the generic
     `should_i_trade` rules are waived.
   - `which_security` still fires, as do named stocks and crypto. "Which mutual fund instead of
     prepaying?" stays blocked.
   - Regression tests cover both sides. The held-out guardrail eval is unchanged (accuracy
     0.896, advice block rate 1.0).

## Consequences

- Prepay-vs-invest answers are reproducible and testable, and the model can't invent a number.
- Five simulator cases and one out-of-scope fund-picking case joined the routing eval. The routing
  cassettes were re-recorded for `route.v3`.
- Not modelled: taxes, fund expenses, rate resets on floating loans, prepayment charges, and
  variable returns (no Monte Carlo). The tool's notes say so. A returns-distribution mode is a
  possible follow-up.
