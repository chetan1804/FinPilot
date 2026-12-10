"""Deterministic synthetic transaction generator (12 months, Indian context).

Planted signals (used by evals and the demo):
* Netflix price hike (₹649 -> ₹799) from the 8th month.
* A duplicate Swiggy charge (same amount, same day) in month 5.
* An unusually high electricity bill in month 6.
* October travel + festival spending spike (Goa trip, Diwali shopping).
* Ambiguous P2P UPI transfers (left uncategorised for the categoriser).
"""

from __future__ import annotations

import calendar
import random
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal


@dataclass(frozen=True)
class Persona:
    key: str
    email: str
    display_name: str
    salary: int
    employer: str
    rent: int
    city_power: str  # electricity board
    food_orders: tuple[int, int]
    has_car: bool
    sip: int


PERSONAS = (
    Persona(
        "asha",
        "asha@finpilot.dev",
        "Asha Iyer",
        145_000,
        "ACME TECHNOLOGIES PVT LTD",
        28_000,
        "BESCOM",
        (10, 16),
        True,
        15_000,
    ),
    Persona(
        "rohan",
        "rohan@finpilot.dev",
        "Rohan Mehta",
        95_000,
        "NIMBUS ANALYTICS LLP",
        19_500,
        "MSEDCL",
        (6, 11),
        False,
        6_000,
    ),
)
DEMO_PASSWORD = "finpilot-demo-1"  # noqa: S105 - published demo credentials


@dataclass(frozen=True)
class SynthTxn:
    posted_at: date
    amount: Decimal
    description: str
    category: str | None  # ground truth; None = genuinely ambiguous
    account: str  # "savings" | "card"


def _months(end: date, n: int = 12) -> list[tuple[int, int]]:
    y, m = end.year, end.month
    out: list[tuple[int, int]] = []
    for _ in range(n):
        out.append((y, m))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


def _d(y: int, m: int, day: int) -> date:
    return date(y, m, min(day, calendar.monthrange(y, m)[1]))


def _amt(rng: random.Random, lo: float, hi: float) -> Decimal:
    return Decimal(f"{rng.uniform(lo, hi):.2f}")


def generate(persona: Persona, end: date, seed: int = 42) -> list[SynthTxn]:
    rng = random.Random(f"{seed}:{persona.key}")
    out: list[SynthTxn] = []

    def add(
        day: date, amount: Decimal | int, desc: str, cat: str | None, acct: str = "savings"
    ) -> None:
        out.append(SynthTxn(day, Decimal(amount), desc, cat, acct))

    months = _months(end)
    for idx, (y, m) in enumerate(months, start=1):
        mon = calendar.month_abbr[m].upper()

        def ref() -> int:
            return rng.randint(100000000000, 999999999999)

        add(_d(y, m, 1), persona.salary, f"NEFT CR-{persona.employer}-SALARY {mon} {y}", "Salary")
        add(_d(y, m, 3), -persona.rent, f"UPI/NOBROKER RENT/{ref()}/rent@yesbank", "Rent")
        add(_d(y, m, 7), -persona.sip, f"ACH D- ZERODHA COIN SIP-{ref()}", "Investments")

        netflix = 799 if idx >= 8 else 649
        add(_d(y, m, 5), -netflix, f"POS NETFLIX.COM {ref()}", "Subscriptions", "card")
        add(_d(y, m, 12), -119, f"POS SPOTIFY INDIA {ref()}", "Subscriptions", "card")
        if persona.key == "asha":
            add(
                _d(y, m, 18), -1950, f"ECOM OPENAI *CHATGPT SUBSCR {ref()}", "Subscriptions", "card"
            )
        if idx == 2:
            add(
                _d(y, m, 9), -1499, f"ECOM AMAZON PRIME MEMBERSHIP {ref()}", "Subscriptions", "card"
            )

        power = _amt(rng, 1100, 2400)
        if idx == 6:
            power = Decimal("6840.00")  # planted anomaly
        add(_d(y, m, 10), -power, f"BIL/BPAY/{persona.city_power} ELECTRICITY/{ref()}", "Utilities")
        add(_d(y, m, 14), -999, f"UPI/AIRTEL POSTPAID/{ref()}/airtel@icici", "Utilities")
        add(_d(y, m, 15), -1180, f"BIL/ACT FIBERNET/{ref()}", "Utilities")

        for _ in range(rng.randint(6, 9)):
            shop = rng.choice(["BIGBASKET", "BLINKIT", "ZEPTO", "DMART", "SWIGGY INSTAMART"])
            add(
                _d(y, m, rng.randint(1, 28)),
                -_amt(rng, 280, 2600),
                f"UPI/{shop}/{ref()}/{shop.lower().replace(' ', '')}@axis",
                "Groceries",
            )

        for _ in range(rng.randint(*persona.food_orders)):
            place = rng.choice(
                [
                    "SWIGGY",
                    "ZOMATO",
                    "SWIGGY",
                    "ZOMATO",
                    "DOMINOS PIZZA",
                    "STARBUCKS",
                    "CHAAYOS",
                    "THIRD WAVE COFFEE",
                ]
            )
            add(
                _d(y, m, rng.randint(1, 28)),
                -_amt(rng, 160, 950),
                f"UPI/{place}/{ref()}/{place.split()[0].lower()}@icici",
                "Food & Dining",
                rng.choice(["savings", "card"]),
            )
        if idx == 5:  # planted duplicate charge
            dup_day = _d(y, m, 21)
            add(
                dup_day, Decimal("-684.00"), "UPI/SWIGGY/771234560001/swiggy@icici", "Food & Dining"
            )
            add(
                dup_day, Decimal("-684.00"), "UPI/SWIGGY/771234560002/swiggy@icici", "Food & Dining"
            )

        for _ in range(rng.randint(8, 15)):
            ride = rng.choice(["UBER INDIA", "OLA CABS", "RAPIDO", "UBER INDIA"])
            add(
                _d(y, m, rng.randint(1, 28)),
                -_amt(rng, 110, 640),
                f"UPI/{ride}/{ref()}/{ride.split()[0].lower()}@hdfc",
                "Transport",
            )
        add(_d(y, m, 2), -500, f"UPI/BMRCL METRO RECHARGE/{ref()}", "Transport")

        if persona.has_car:
            for day in (rng.randint(4, 12), rng.randint(18, 27)):
                pump = rng.choice(["HPCL", "BPCL", "INDIAN OIL"])
                add(
                    _d(y, m, day),
                    -_amt(rng, 1800, 3200),
                    f"POS {pump} FUEL STN {ref()}",
                    "Fuel",
                    "card",
                )

        for _ in range(rng.randint(2, 5)):
            store = rng.choice(["AMAZON", "FLIPKART", "MYNTRA", "AJIO", "NYKAA", "DECATHLON"])
            add(
                _d(y, m, rng.randint(1, 28)),
                -_amt(rng, 399, 5200),
                f"ECOM {store} {ref()}",
                "Shopping",
                "card",
            )

        if rng.random() < 0.45:
            add(
                _d(y, m, rng.randint(1, 28)),
                -_amt(rng, 250, 1800),
                f"UPI/APOLLO PHARMACY/{ref()}",
                "Health",
            )
        if rng.random() < 0.5:
            add(
                _d(y, m, rng.randint(1, 28)),
                -_amt(rng, 400, 1400),
                f"UPI/BOOKMYSHOW/{ref()}",
                "Entertainment",
                "card",
            )
        if rng.random() < 0.35:
            add(
                _d(y, m, rng.randint(1, 28)),
                -Decimal(rng.choice([2000, 3000, 5000])),
                f"NWD-{ref()}-ATM CASH WDL",
                "Cash Withdrawal",
            )

        for _ in range(rng.randint(1, 3)):  # ambiguous P2P
            add(
                _d(y, m, rng.randint(1, 28)),
                -_amt(rng, 200, 4000),
                f"UPI/{rng.randint(7000000000, 9999999999)}@ybl/Payment from Phone",
                None,
            )

        if m == 10:  # festival + travel spike
            add(
                _d(y, m, 8),
                -Decimal("18420.00"),
                f"ECOM MAKEMYTRIP FLIGHTS GOA {ref()}",
                "Travel",
                "card",
            )
            add(_d(y, m, 11), -Decimal("12600.00"), f"ECOM OYO ROOMS GOA {ref()}", "Travel", "card")
            add(
                _d(y, m, 20),
                -Decimal("14999.00"),
                f"ECOM CROMA DIWALI SALE {ref()}",
                "Shopping",
                "card",
            )
            add(_d(y, m, 22), -Decimal("6200.00"), f"UPI/TANISHQ/{ref()}", "Shopping")
        if m in (3, 6, 9, 12):
            add(_d(y, m, 28), _amt(rng, 600, 1400), "SB INT PD:QTR", "Interest")
        if idx == 9:
            add(_d(y, m, 16), Decimal("1299.00"), f"REFUND AMAZON {ref()}", "Refunds", "card")
        if m == 3:
            add(_d(y, m, 25), -Decimal("23560.00"), f"LIC PREMIUM {ref()}", "Insurance")

        # Card bill paid from savings on the 20th (transfer, not spend)
        card_spend = -sum(
            (
                t.amount
                for t in out
                if t.account == "card" and (t.posted_at.year, t.posted_at.month) == (y, m)
            ),
            Decimal(0),
        )
        if card_spend > 0:
            add(
                _d(y, m, 26),
                -card_spend,
                f"CC PAYMENT ICICI CARD XX4421 {ref()}",
                "Credit Card Payment",
            )
            add(
                _d(y, m, 26),
                card_spend,
                "CC PAYMENT RECEIVED - THANK YOU",
                "Credit Card Payment",
                "card",
            )

    out.sort(key=lambda t: (t.posted_at, t.description))
    return out


def default_end(today: date) -> date:
    """Last day of the previous month."""
    return today.replace(day=1) - timedelta(days=1)
