# ADR-0024: Upcoming payments: recurring debits, SIPs, loan EMIs and tax dates in one list

- Status: Accepted
- Date: 2026-12-13

## Context

"What's going out this month, and will my account cover it?" needs data that NetFinMantra already
has, spread across four places:
- recurring bank debits (rent, bills, subscriptions), found by `app/ml/recurring.py`;
- SIPs, detected from fund transactions (ADR-0017);
- loans with an EMI, entered in net worth (ADR-0020);
- bank balances, also in net worth.

Nothing put them together on a calendar.

## Decision

1. **One list, built on read.** Nothing new is stored except the day a loan's EMI is debited
   (`net_worth_items.emi_day`, migration 0013, optional, 1–31). The day is entered with the
   loan on the Net worth page.
2. **Sources and de-duplication.**
   - **SIPs come from the portfolio,** one row per fund, on their usual day. The bank debit
     that funds them (category Investments) is then dropped, so a SIP is never counted twice.
   - **Recurring bank debits** become bills, subscriptions, EMIs (category "EMI & Loans") or
     insurance premiums. Each keeps its own cadence and next expected date.
   - **Net worth EMIs** are added unless the same amount (within 3%) already shows as a bank
     EMI. They stop after the loan's remaining EMIs. A loan without an EMI day gets a note
     instead of a guessed date.
   - **Income tax dates** in the window, with no amount:
     - the four advance tax instalments;
     - the 31 March deadline for 80C and 80D, with the 80C room left (ADR-0019);
     - the 31 July return due date.
3. **Dates in `app/schedule/upcoming.py`**, pure.
   - A monthly payment keeps its day, clamped in short months: a 31st payment falls on 28
     February and returns to 31 March.
   - **"Not imported" is not "missed."** A date after the last imported transaction but
     before today shows as "not imported yet", with its own total, never as overdue. Those
     payments may well have been made. Net worth EMIs don't come from transactions, so they
     are never marked this way.
4. **Totals.**
   - Due in the next 7 days and in the window (7–120 days, 30 by default).
   - Totals by type and by week.
   - Bank balance minus everything due, saying plainly that income isn't counted.
   - A low-balance warning when the balance is below what is due in the next 7 days.
5. **Surfaces.**
   - **API:** `GET /upcoming?days=`.
   - **Chat:** an `upcoming_payments` tool for the insights specialist, with a code-written
     headline. Prompts: `insights/system.v2`, `route.v11` (payments due soon go to insights),
     `plan.v10`.
   - **Web:** a page at `/upcoming` with:
     - a 7, 30, 60 or 90 day switch;
     - tiles;
     - a list by date;
     - totals by type and by week;
     - a "not imported yet" section.

## Consequences

- One place answers "what's due this week?", using only data the user already gave.
- **Recurring detection decides what counts.**
  - A new bill shows up only after a few months of charges.
  - A cancelled one drops out once its expected date passes without a charge.
  - Irregular amounts (electricity) are shown at the latest amount.
- The balance check is deliberately simple: no salary or other income, and only balances
  entered in net worth. It is a warning, not a cash-flow forecast.
- Merchant names come from the normalised bank narration (for example "Act Fibernet"), not
  from a curated list.
