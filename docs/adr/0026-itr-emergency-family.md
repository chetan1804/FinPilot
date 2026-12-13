# ADR-0026: Capital gains for the ITR, the emergency fund check, and the family view

- Status: Accepted
- Date: 2026-12-13

## Context

Three questions NetFinMantra could almost answer already:

- **"What do I put in my ITR for my fund sales?"** The capital gains report (ADR-0018) had the
  totals and the estimated tax, but not the layout the return asks for. It also skipped
  grandfathering for equity bought before 1 Feb 2018.
- **"How long could we manage without my income?"** Spending (from transactions), bank
  balances and FDs (net worth) and debt funds (portfolio) were all known, but never put
  together.
- **"What do we own as a family?"** Every figure was per user, and RLS keeps each user's rows
  invisible to everyone else (ADR-0004).

## Decision

### Capital gains for the ITR

1. **Grandfathering** (section 112A). For long-term equity bought before 1 Feb 2018, the cost
   is the higher of the actual cost and the lower of the 31 Jan 2018 value and the sale value.
   - The 31 Jan 2018 value comes from the NAV history: the NAV on that day, or the last one in
     the week before it.
   - If there is no NAV on record, the actual cost stays and a note says the cost may be higher.
2. **Schedule 112A.** One line per fund: units, sale value, actual cost, 31 Jan 2018 value,
   the cost used, and the gain.
3. **Schedule CG by period.** Each kind of gain (111A, 112A, slab, 112), split by the five
   periods the ITR uses for advance-tax interest (up to 15 Jun, …, 16 Mar to 31 Mar).
   - Gains are net within each kind and before set-off, which is how the form asks for them.
4. **CSV download** (`GET /portfolio/capital-gains.csv`): sales, Schedule 112A and the period
   table.
   - Fund names come from imported statements, so a name starting with `=`, `+`, `-` or `@`
     is prefixed with `'` (CSV formula injection).
   - The page labels it an estimate to check before filing.

### Emergency fund

5. **Reachable money, in tiers** (`app.emergency.fund`, pure):
   - bank balances (today);
   - liquid, overnight, money market, ultra short, low and short duration debt funds (a day
     or two);
   - FDs (can be broken early for a small penalty).
   Left out: equity funds, stocks, gold, property, PPF, EPF and NPS (can fall, or can't be
   taken out at short notice), and funds linked to a goal (already set aside).
6. **The monthly need** is the 6-month average spending the retirement planner uses (without
   EMIs and transfers), plus the EMIs of loans in net worth. EMIs are counted once.
7. **The target** is 6 months, or 9 when the insurance profile records dependents. A target
   picked on the page (1 to 24 months through the API) is used for that check only, not saved.
   The chat tool takes no target: in a live test the 3B model passed `months: 6` to a question
   that gave none, which swapped the 9-month default for 6.
8. **Status:** enough (at or above the target), building (3 months or more), low (under 3), or
   no spending to measure against.
9. A savings goal called "emergency …" gets a note: its saved amount is counted where the
   money is kept, not a second time.

### Family view

10. **`family_shares`** (migration 0015): `owner_id` lets `viewer_id` see a summary.
    - The owner creates it, by the viewer's email. That is the consent.
    - Either side can remove it. There are no updates.
    - RLS: a row is visible to its owner and its viewer; only the owner can insert it; either
      can delete it.
11. **The data tables keep owner-only RLS.** The family service:
    - lists the shares that point at the viewer, in the viewer's own session (RLS applies);
    - then reads each owner's summary in a separate session under the owner's context, the
      same rows the owner would see.
    Only the summary leaves that session: net worth, assets, loans, fund value, invested, gain,
    XIRR, EMIs and emergency months. Never transactions, holdings or chats.
12. **The answer cache** (ADR-0001) was keyed by the user's own data version. A cached family
    answer could have outlived a sharer's change, or the share itself. The key now includes the
    data version of everyone who shares with the viewer. After a share is removed, the key
    goes back to one whose answers never held that person's figures.
13. **Chat.** `emergency_fund` goes to the planner (next to the insurance check);
    `family_overview` goes to the portfolio specialist, which already answers net worth. Both
    have a headline written in code, and the prompts say to start with it word for word.

## Consequences

- The ITR figures are as good as the statements imported. Gains booked outside NetFinMantra, and
  losses carried forward, are not in them (already noted on the report).
- Demo data starts in 2023, so the demo never shows grandfathering. Unit tests cover it.
- Sharing by email tells the sharer whether an email has a NetFinMantra account (a 404 otherwise).
  That is acceptable for a family tool behind login and the API rate limit. A public product
  would send an invitation instead.
- A share is one-way. A couple who both want the combined view each share with the other.
- The family service reads several users' data in one request, so it is the one place that
  opens sessions for someone other than the caller. It does that only for owners whose share
  the viewer's own RLS context can see.

## Answer wording and routing

- In the live test the planner called `emergency_fund` and its figures passed grounding, but it
  paraphrased the headline instead of quoting it. Not tuned further.
- Routing accuracy went from 0.9315 to 0.9103 (gate 0.875). All five new cases route correctly.
  Four of the seven misses were already failing; the other two (a Swiggy order count and a
  month-end forecast) are on cases this change didn't touch. Not tuned to the eval wording.

## Alternatives considered

- **An RLS policy that lets viewers read the owner's rows.** Rejected: it would widen every
  data table's policy and expose raw rows (every transaction) where only totals are needed.
- **Saving an emergency fund target.** Not needed yet: the default follows dependents, and a
  chosen target is one click away.
