# ADR-0022: Goal planner: required SIP from linked funds, with inflation and step-up

- Status: Accepted
- Date: 2026-12-13

## Context

NetFinMantra already had savings goals: a name, a target, an amount saved and an optional date. It
also had a what-if SIP projection (ADR-0016). What it lacked was the question people actually
ask about a goal: **"how much do I need to invest every month, and am I on track?"** That needs
four things:
- a target that rises with inflation;
- the money already set aside, which for most people sits in mutual funds, not in the goal's
  "saved" number;
- the SIPs already running into those funds;
- the inverse of the SIP projection: from a target to a monthly amount, with a yearly step-up.

## Decision

1. **Plan settings on each goal** (migration 0011): `inflation_pct` (default 6),
   `expected_return_pct` (default 12) and `step_up_pct` (default 0). The target is in
   **today's money**.
2. **Funds set aside for a goal.** A new `goal_funds` table (RLS, owner only) links funds the
   user holds to a goal. A fund counts toward **one goal at most** (unique per user and fund),
   so nothing is counted twice. Linking a fund to a second goal moves it.
   - A goal's **corpus** is its saved amount plus the linked funds' current value.
   - A goal's **monthly SIP** is the active SIPs (ADR-0017 detection) into those funds.
3. **Maths in `app/sim/goals.py`**, pure and using the same conventions as the what-if SIP:
   monthly compounding at the effective monthly rate, instalments at month end, step-up every
   12 months. A unit test checks the two agree.
   - The target at the date is today's target grown by inflation.
   - **Required SIP:** (target − corpus grown) ÷ value of a ₹1 SIP with the step-up, so it is
     the exact inverse.
   - **Status:**
     - "funded": the corpus already covers the target;
     - "on track": projected at 100% or more;
     - "close": 90% or more;
     - "behind": below 90%;
     - "date passed";
     - "no date".
   - **Reach date:** when the corpus plus the current SIP catch a target that keeps rising with
     inflation. Shown only if a SIP is running, and only within 40 years.
   - The projection assumes the current SIP rises by the goal's step-up too, the same
     assumption as the required SIP, so the two compare like for like.
4. **Surfaces.**
   - **API:**
     - `GET /goals/plan`: every goal, totals, and SIPs not linked to any goal;
     - `PUT /goals/{id}/plan`: target, date, saved amount, assumptions and linked funds;
     - `POST /goals/plan/calculate`: a stateless required-SIP calculator.
   - **Chat:** two tools for the planner specialist, `goal_plan_status` and `required_sip`; the
     simulator also gets `required_sip`. Headlines are written in code. Prompts:
     `planner/system.v2`, `simulator/system.v2`, `route.v9` (goal progress and "how much SIP
     for X" go to the planner) and `plan.v8`. Amounts accept "50 lakh" through `InrAmount`.
   - **Web:** a page at `/goals`, linked from the nav and from Budgets & goals, with:
     - a card per goal with progress, SIP now vs needed, and the shortfall or reach date;
     - an editor for the plan and linked funds;
     - SIPs not linked to a goal;
     - the calculator.
5. **Demo data.** Asha has three goals:
   - college: behind, needs about ₹2,800 more a month;
   - house: on track;
   - emergency fund: no date.

   Rohan's car goal is behind. Funds are linked so each goal's SIPs come from real holdings.

## Consequences

- Answers to "am I on track?" use the user's actual funds and SIPs, not a number they typed
  once.
- Everything is an illustration: return, inflation and step-up are stated with every figure.
  NetFinMantra never names a fund to invest in.
- Goals without a date have no required SIP; the page asks for a date.
- Funds can't be split across goals (for example 60% of a flexi cap fund for college). That
  would need weights on `goal_funds`, and can come later.
- **Routing.** Routing accuracy is 0.8955 after this change (0.9077 before; the floor is 0.875).
  The 3B router still sends "will I have enough for my goal at this rate?" to the simulator,
  and one coding question to the analyst, despite a general note in rule 6 that a user's own
  goals belong to the planner. The simulator also has `required_sip`, so a misrouted "how much
  SIP" question still gets a correct figure; goal progress itself needs the planner.

