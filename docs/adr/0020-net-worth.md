# ADR-0020: Net worth: items valued forward from a date, snapshots for the trend

- Status: Accepted
- Date: 2026-12-13

## Context

NetFinMantra knows a user's mutual funds (ADR-0017) and their bank transactions. It doesn't know their
other assets (FD, PPF, EPF, NPS, gold, property, stocks) or what they still owe on loans. Net worth
is the number people check to see whether they are getting richer, so it needs all of these.

Accounts carry no balance: transactions give the flow, not the level. Most other assets change on
their own in predictable ways: FDs and PPF earn interest, and loans shrink with each EMI. Asking
users to update every figure every month would mean the figures go stale.

## Decision

1. **An item is a value on a date.** `net_worth_items` (migration 0009, owner RLS) stores the
   following for each asset or liability:
   - side and kind;
   - name;
   - the amount on `as_of`;
   - optionally, a rate, an EMI and a linked account.
2. **Valued forward to today in code**, in `app/networth/valuation.py` (pure functions):
   - **Bank balance linked to an account:** the amount plus the account's transactions after
     `as_of`.
   - **FD:** quarterly compounding.
   - **PPF and EPF:** annual compounding, pro rata. This is an estimate, because both credit
     interest once a year.
   - **Loans with a rate and EMI:** one month's interest added, then one EMI taken off, for each
     whole month. EMIs left are also shown.
   - An EMI on the 31st falls on the last day of shorter months.
   - **Everything else:** stays as entered.
   - **Mutual funds:** not stored as items; they come live from the portfolio.
3. **Allocation by asset class.** Funds are split by their own class (equity, debt, hybrid,
   gold). Items map by kind:
   - bank → cash;
   - FD, PPF and EPF → debt;
   - NPS → hybrid;
   - stocks → equity;
   - gold → gold;
   - property → real estate.
4. **Trend from snapshots.** Every status read upserts this month's totals into
   `net_worth_snapshots`. The trend is the last 24 months of snapshots. The 12-month change
   compares against the snapshot from 12 months back, if there is one.
   - **Why not rebuild the history:** items entered today have no history, and a reconstruction
     would be invented.
   - **Demo data:** the seed back-fills 12 month-ends for the demo personas with the same
     valuation code and the portfolio's monthly history, marked `source = 'seed'`.
5. **Surfaces.**
   - **API:** `GET /net-worth`; `POST`, `PUT` and `DELETE /net-worth/items`.
   - **Agent:** no new route. Net worth joins the **portfolio** specialist and route
     (`route.v7`, `plan.v6`, `portfolio/system.v3`), since it is the same "my wealth" question and
     shares the fund figures.
     - `net_worth_status` returns a headline written in code.
     - `add_net_worth_item` only proposes; the user approves (ADR-0006).
   - **Web:** a Net worth page with:
     - totals, the 12-month change, debt as a share of assets and monthly EMIs;
     - the trend chart and the allocation;
     - lists of assets and liabilities with add, edit and remove;
     - a chat card.

## Consequences

- **Demo:** Asha sees a 12-month trend, with mutual funds, a linked HDFC Savings balance, FD,
  PPF, EPF, gold and a car loan with its EMIs left.
- **Recording an old loan today makes the trend fall this month.** The snapshots only see it from
  now on. The same applies to any item recorded late. This is the honest reading of what NetFinMantra
  knew, and the page labels the trend "month-end snapshots".
- **Rough edges:**
  - an unlinked bank balance goes stale until the user updates it;
  - stocks, gold and property don't track prices;
  - the PPF/EPF estimate drifts from the yearly credit by a little within a year.
- **Not modelled:**
  - prepayments and rate changes on loans (edit the loan to restate it);
  - EPF contributions after `as_of`;
  - the tax saver's EPF entry stays separate. Linking them is a possible follow-up.
- **Routing:** route accuracy 0.9048 on 63 cases, up from 0.90. The one new miss: the 3B
  router sends "I have a fixed deposit of 2 lakh at 7 percent" to the document specialist,
  probably because of the word "record" in that route. Left as it is rather than tuned.
