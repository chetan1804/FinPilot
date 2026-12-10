"""System categories and categorisation rules (shared, `user_id IS NULL`).

Category ids are deterministic (uuid5) so seeds, evals and tests can refer to them.

Revision ID: 0003
Revises: 0002
"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NS = uuid.UUID("6f1c3c1e-5f0b-4f9e-9a4e-0d3f1a2b3c4d")

CATEGORIES: dict[str, str] = {
    "Food & Dining": "expense",
    "Groceries": "expense",
    "Transport": "expense",
    "Fuel": "expense",
    "Shopping": "expense",
    "Utilities": "expense",
    "Rent": "expense",
    "Subscriptions": "expense",
    "Entertainment": "expense",
    "Health": "expense",
    "Education": "expense",
    "Travel": "expense",
    "Insurance": "expense",
    "Personal Care": "expense",
    "EMI & Loans": "expense",
    "Fees & Charges": "expense",
    "Gifts & Donations": "expense",
    "Taxes": "expense",
    "Cash Withdrawal": "expense",
    "Salary": "income",
    "Interest": "income",
    "Refunds": "income",
    "Other Income": "income",
    "Transfers": "transfer",
    "Credit Card Payment": "transfer",
    "Investments": "transfer",
}

# (regex on lower-cased merchant/description, category, priority). Lower priority wins.
RULES: list[tuple[str, str, int]] = [
    (r"\b(salary|sal cr|payroll)\b", "Salary", 10),
    (r"\b(int\.? ?pd|interest (credit|paid)|sb int)\b", "Interest", 10),
    (r"\b(refund|reversal|cashback)\b", "Refunds", 20),
    (r"\b(cc ?payment|credit card (bill|payment)|card bill)\b", "Credit Card Payment", 15),
    (r"\b(sip|mutual fund|zerodha|groww|coin by|nps|ppf|indmoney)\b", "Investments", 20),
    (r"\b(emi|loan|bajaj fin|home loan)\b", "EMI & Loans", 25),
    (r"\b(atm|cash wdl|nwd|cash withdrawal)\b", "Cash Withdrawal", 25),
    (r"\b(swiggy|zomato|dominos|domino's|mcdonald|kfc|starbucks|cafe|restaurant|eatsure|"
     r"pizza hut|burger king|haldiram|chaayos)\b", "Food & Dining", 50),
    (r"\b(bigbasket|blinkit|zepto|dmart|grofers|jiomart|more retail|nature'?s basket|"
     r"instamart|reliance fresh|spencer)\b", "Groceries", 50),
    (r"\b(uber|ola|rapido|metro|irctc|redbus|namma yatri|fastag)\b", "Transport", 50),
    (r"\b(petrol|fuel|hpcl|bpcl|indian oil|iocl|shell)\b", "Fuel", 50),
    (r"\b(netflix|spotify|prime video|amazon prime|hotstar|jiocinema|youtube premium|"
     r"apple\.com|icloud|google one|chatgpt|openai|zee5|sonyliv|audible|linkedin premium)\b",
     "Subscriptions", 40),
    (r"\b(amazon|flipkart|myntra|ajio|nykaa|meesho|tata cliq|croma|decathlon|ikea)\b",
     "Shopping", 60),
    (r"\b(electricity|bescom|msedcl|tata power|adani elec|water bill|gas bill|"
     r"airtel|jio|vodafone|vi postpaid|bsnl|act fibernet|broadband|indane|bharat gas)\b",
     "Utilities", 45),
    (r"\b(rent|nobroker|house rent)\b", "Rent", 30),
    (r"\b(bookmyshow|pvr|inox|steam|playstation)\b", "Entertainment", 55),
    (r"\b(apollo|pharmeasy|1mg|netmeds|medplus|hospital|clinic|practo|diagnostic)\b",
     "Health", 50),
    (r"\b(udemy|coursera|byju|unacademy|school fee|college fee|tuition)\b", "Education", 50),
    (r"\b(makemytrip|goibibo|indigo|air india|vistara|akasa|oyo|airbnb|cleartrip|booking\.com)\b",
     "Travel", 50),
    (r"\b(lic|insurance|policybazaar|hdfc ergo|icici lombard|star health)\b", "Insurance", 40),
    (r"\b(salon|urban company|spa|lakme)\b", "Personal Care", 55),
    (r"\b(gst|income tax|tds|advance tax)\b", "Taxes", 35),
    (r"\b(charges|fee|penalty|annual fee|gst on charges|sms alert)\b", "Fees & Charges", 70),
    (r"\b(donation|charity|temple|giveindia|ketto)\b", "Gifts & Donations", 55),
]


def category_id(name: str) -> uuid.UUID:
    return uuid.uuid5(NS, f"category:{name}")


def upgrade() -> None:
    categories = sa.table(
        "categories",
        sa.column("id", sa.Uuid),
        sa.column("user_id", sa.Uuid),
        sa.column("name", sa.String),
        sa.column("kind", postgresql.ENUM(name="category_kind", create_type=False)),
    )
    rules = sa.table(
        "category_rules",
        sa.column("id", sa.Uuid),
        sa.column("user_id", sa.Uuid),
        sa.column("pattern", sa.String),
        sa.column("category_id", sa.Uuid),
        sa.column("priority", sa.Integer),
        sa.column("origin", sa.String),
    )
    op.bulk_insert(
        categories,
        [
            {"id": category_id(name), "user_id": None, "name": name, "kind": kind}
            for name, kind in CATEGORIES.items()
        ],
    )
    op.bulk_insert(
        rules,
        [
            {
                "id": uuid.uuid5(NS, f"rule:{pattern}"),
                "user_id": None,
                "pattern": pattern,
                "category_id": category_id(cat),
                "priority": priority,
                "origin": "system",
            }
            for pattern, cat, priority in RULES
        ],
    )


def downgrade() -> None:
    op.execute("DELETE FROM category_rules WHERE user_id IS NULL AND origin = 'system'")
    op.execute("DELETE FROM categories WHERE user_id IS NULL")
