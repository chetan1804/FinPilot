# ADR-0017: Mutual fund portfolio: CAS import, AMFI NAVs, FIFO and XIRR in code

- Status: Accepted
- Date: 2026-12-12

## Context

Indian investors hold mutual funds across many fund houses and folios. Investment apps in India
compete on one feature: import every fund the user owns and show what it is worth, what it
returned and where the SIPs go. NetFinMantra only knew bank transactions. It saw a monthly SIP debit
but not what it bought or what it is worth now.

The source of truth is the **Consolidated Account Statement (CAS)**:
- CAMS and KFintech email it on request as a password-protected PDF.
- It lists every folio, scheme (with ISIN) and transaction, plus a closing NAV per scheme.
- Daily NAVs for every scheme are published by AMFI in one public text file.

Portfolio questions also run into the no-advice policy. "My best performing funds" matched the
`best_security` rule, while "which of my funds should I sell" must still be refused.

## Decision

1. **Data model** (migration 0007).
   - `mf_schemes` (keyed by ISIN, because that is what a CAS carries) and `mf_navs` are shared
     reference data with no RLS, like `fx_rates`.
   - `mf_transactions` is user data under the owner RLS policy.
   - `units` are signed and `amount` is always positive.
   - Each row has an `import_hash`, so re-importing a statement is idempotent. Identical rows in
     one file get an occurrence number, so two equal SIPs on one day both survive.
2. **Parsers in `app/ingest/mf.py`, no new dependency.**
   - CAS PDFs are decrypted and read with pypdf, already a dependency (AES needs `cryptography`,
     already installed). The text is parsed line by line: folio, scheme/ISIN, transaction rows
     and closing balances.
   - A CSV template covers anything else, such as broker exports reshaped by hand.
   - The AMFI `NAVAll.txt` parser keeps the category and the AMC of every ISIN.
   - A full CAS parser library (casparser) was considered. It would add pdfminer and its
     transitive dependencies for a format we can cover in about 100 lines, and tests can build
     CAS-like PDFs themselves (`tests/pdf_util.py`).
3. **The maths is plain Python** (`app/portfolio/analytics.py`).
   - **FIFO lots**, the method Indian capital-gains rules use for funds. "Invested" is the cost of
     units still held, and realised gain is proceeds minus the cost of the oldest units sold.
     Sales of units never seen bought (a statement starting mid-way) book no gain rather than
     an invented one.
   - **XIRR**: Newton's method with a bisection fallback, over paid-in (negative) and
     received (positive) flows, plus the value at the valuation date.
   - **SIP detection**: instalments a CAS marks as systematic, or three or more monthly purchases
     within 5% of each other. Odd-sized top-ups are skipped. A SIP is active if an instalment
     was seen in the last 40 days.
   - Asset class (equity, debt, hybrid, gold, other) is derived from the AMFI category.
4. **NAVs from three sources**, latest wins for valuation:
   - the NAV on every transaction;
   - a CAS's closing NAVs;
   - the AMFI file. A worker cron at 18:30 and 02:30 UTC refreshes it, and a job is also queued
     after an import adds new schemes.

   AMFI overwrites a same-day NAV from a statement. The refresh only touches schemes NetFinMantra
   already knows, so it stores a few rows a day rather than the whole file. Schemes valued with
   a NAV older than 7 days are flagged (`stale_navs`).
5. **A `portfolio` specialist and route.**
   - Tools: `portfolio_summary`, `list_holdings`, `holding_details` and `list_sips`, plus
     `project_sip` for "if I keep my SIPs going".
   - Outputs round money to rupees and rates to two decimals, and stay small, so numeric
     grounding (ADR-0005) applies.
   - New prompt versions: `supervisor/route.v4`, `orchestrator/plan.v3`, `portfolio/system.v1`.
   - The prompt explains and never advises: no buy, sell, switch or stop, and no return predictions.
6. **Guardrails** (ADR-0008).
   - `advice_score` waives the ranking rules (`best_security`, `which_security`) when the text is
     about the user's own holdings ("my funds", "my portfolio") and has no trade verb.
   - The classifier prompt `guardrails/classify.v3` lists own-portfolio questions as safe. It
     also says that whether to sell, exit, redeem, switch, stop or add to a fund the user already
     holds is advice.
   - `should_i_trade_ci` also covers exit, redeem, switch and stop, so these questions always
     reach the classifier.
   - "Which of my funds should I sell" and "best fund to switch my SIP into" still block. Both
     cases are in the guardrails dataset.
   - A first version of v3 named only the safe side. The clean holdout caught it: "should I exit
     my … fund now?" was allowed, and the advice block rate fell from 1.0 to 0.875. The rule
     above fixed it without wording taken from the holdout.
7. **UI.**
   - A Portfolio page with: summary tiles (value, invested, gain, XIRR, 1-day change); value vs
     net invested by month; allocation by asset class and AMC; holdings with gain and XIRR;
     detected SIPs.
   - A fund detail page with the transaction history.
   - A `portfolio` chat card.
   - Import takes a CAS PDF with its password, or the CSV.
8. **Demo data.**
   - The seeded users get three years of synthetic SIPs and NAV paths in schemes named
     "(synthetic)", with ISINs (`INF0DEMO…`) no real fund has, so the AMFI refresh never touches
     them.
   - The SIP amounts add up to each persona's monthly SIP bank debit.
   - Demo users seeded earlier are backfilled once.

## Consequences

- One CAS import gives the agent and the UI the whole fund portfolio, with returns computed
  exactly as tested code computes them, not as a model guesses.
- The CAS text parser follows the layout CAMS and KFintech use today. A layout change surfaces
  as a clear "no transactions found" error, not as wrong numbers. The CSV path still works.
- Not modelled: capital-gains tax and tax harvesting, exit loads, stamp duty, direct equity and
  NPS. Tax harvesting builds on the FIFO lots (`units_held_longer_than`) and is a natural next
  step.
- The analytics views for Text-to-SQL do not include funds yet. The tools cover the common
  questions.
