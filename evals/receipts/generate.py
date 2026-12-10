"""Generate SYNTHETIC receipt images with ground-truth labels for the extraction eval.

    cd backend && PYTHONPATH=..:. uv run python -m evals.receipts.generate [--n 24]

Merchants are fictional, and every image is stamped "SYNTHETIC SAMPLE - NOT A REAL RECEIPT".
Variation: layouts, date formats (DD/MM/YYYY, DD-Mon-YYYY, YYYY-MM-DD), GST lines, item
counts, slight rotation and noise. Writes evals/datasets/receipts/*.png and labels.jsonl.
"""

from __future__ import annotations

import argparse
import json
import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parents[1] / "datasets" / "receipts"
MERCHANTS = [
    (
        "Green Basket Supermarket",
        "Groceries",
        [
            ("Basmati Rice 5kg", 620),
            ("Toor Dal 1kg", 165),
            ("Amul Butter 500g", 285),
            ("Tomatoes 1kg", 48),
            ("Onions 2kg", 70),
            ("Milk 1L x4", 248),
            ("Atta 10kg", 455),
        ],
    ),
    (
        "Cafe Monsoon",
        "Food & Dining",
        [
            ("Masala Chai", 90),
            ("Cold Coffee", 180),
            ("Paneer Sandwich", 220),
            ("Veg Puff", 60),
            ("Chocolate Brownie", 150),
            ("Filter Coffee", 110),
        ],
    ),
    (
        "Spice Route Kitchen",
        "Food & Dining",
        [
            ("Butter Chicken", 420),
            ("Dal Makhani", 290),
            ("Garlic Naan x3", 180),
            ("Jeera Rice", 210),
            ("Gulab Jamun", 120),
            ("Fresh Lime Soda", 90),
        ],
    ),
    (
        "MediPlus Pharmacy",
        "Health",
        [
            ("Paracetamol 650 strip", 32),
            ("Vitamin D3 sachet x4", 116),
            ("Cough Syrup 100ml", 125),
            ("ORS pack x5", 105),
            ("Bandage roll", 45),
        ],
    ),
    (
        "Urban Threads Apparel",
        "Shopping",
        [("Cotton Kurta", 1299), ("Denim Jeans", 1899), ("Socks pack", 349), ("T-Shirt", 599)],
    ),
    (
        "QuickFix Hardware",
        "Shopping",
        [
            ("LED Bulb 9W x2", 260),
            ("Extension Board", 549),
            ("Screwdriver Set", 399),
            ("Wall Hooks pack", 120),
        ],
    ),
    (
        "Sharma General Store",
        "Groceries",
        [
            ("Sugar 1kg", 46),
            ("Tea 500g", 280),
            ("Biscuits x3", 90),
            ("Soap x4", 176),
            ("Detergent 1kg", 145),
        ],
    ),
    (
        "Page Turner Books",
        "Education",
        [
            ("Notebook pack", 240),
            ("Novel - paperback", 399),
            ("Pens x10", 100),
            ("Geometry Box", 150),
        ],
    ),
]
DATE_FORMATS = ["%d/%m/%Y", "%d-%b-%Y", "%Y-%m-%d", "%d.%m.%Y"]
GST_RATES = [Decimal("0.05"), Decimal("0.12"), Decimal("0.18")]


def q(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def render(rng: random.Random, idx: int) -> dict[str, object]:
    merchant, category, catalogue = rng.choice(MERCHANTS)
    items = rng.sample(catalogue, k=rng.randint(2, min(5, len(catalogue))))
    lines = [
        (name, Decimal(price) * (rng.randint(1, 2) if price < 200 else 1)) for name, price in items
    ]
    subtotal = sum((p for _, p in lines), Decimal(0))
    gst_rate = rng.choice(GST_RATES) if rng.random() < 0.75 else None
    gst = q(subtotal * gst_rate) if gst_rate else None
    total = q(subtotal + (gst or Decimal(0)))
    day = date(2026, 1, 1) + timedelta(days=rng.randint(0, 330))
    fmt = rng.choice(DATE_FORMATS)
    payment = rng.choice(["UPI", "CARD", "CASH"])

    font = ImageFont.load_default(size=22)
    big = ImageFont.load_default(size=30)
    small = ImageFont.load_default(size=16)
    width = 640
    height = 380 + 36 * len(lines) + (40 if gst else 0)
    img = Image.new("RGB", (width, height), (252, 251, 247))
    d = ImageDraw.Draw(img)
    y = 20
    d.text((width // 2, y), merchant.upper(), font=big, fill=(20, 20, 20), anchor="mt")
    y += 42
    d.text(
        (width // 2, y),
        f"GSTIN 29ABCDE{1000 + idx}F1Z5  |  Bengaluru",
        font=small,
        fill=(60, 60, 60),
        anchor="mt",
    )
    y += 30
    d.text((30, y), f"Bill No: {rng.randint(10000, 99999)}", font=font, fill=(0, 0, 0))
    d.text((width - 30, y), f"Date: {day.strftime(fmt)}", font=font, fill=(0, 0, 0), anchor="ra")
    y += 40
    d.line((30, y, width - 30, y), fill=(0, 0, 0), width=2)
    y += 12
    for name, price in lines:
        d.text((30, y), name, font=font, fill=(0, 0, 0))
        d.text((width - 30, y), f"{price:.2f}", font=font, fill=(0, 0, 0), anchor="ra")
        y += 36
    d.line((30, y, width - 30, y), fill=(0, 0, 0), width=1)
    y += 12
    d.text((30, y), "Subtotal", font=font, fill=(0, 0, 0))
    d.text((width - 30, y), f"{subtotal:.2f}", font=font, fill=(0, 0, 0), anchor="ra")
    y += 36
    if gst and gst_rate:
        half = gst_rate * 50
        d.text((30, y), f"CGST {half:.1f}% + SGST {half:.1f}%", font=font, fill=(0, 0, 0))
        d.text((width - 30, y), f"{gst:.2f}", font=font, fill=(0, 0, 0), anchor="ra")
        y += 40
    d.text((30, y), "GRAND TOTAL", font=big, fill=(0, 0, 0))
    d.text((width - 30, y), f"Rs {total:.2f}", font=big, fill=(0, 0, 0), anchor="ra")
    y += 50
    d.text((30, y), f"Paid by {payment}", font=font, fill=(0, 0, 0))
    y += 40
    d.text(
        (width // 2, y),
        "SYNTHETIC SAMPLE - NOT A REAL RECEIPT",
        font=small,
        fill=(170, 30, 30),
        anchor="mt",
    )
    img = img.rotate(rng.uniform(-2.5, 2.5), expand=True, fillcolor=(235, 235, 235))
    if rng.random() < 0.4:
        img = img.filter(ImageFilter.GaussianBlur(radius=0.6))
    name = f"receipt_{idx:03d}.png"
    img.save(OUT / name)
    return {
        "id": f"r{idx:03d}",
        "file": name,
        "merchant": merchant,
        "date": day.isoformat(),
        "total": str(total),
        "tax": str(gst) if gst else None,
        "category": category,
        "payment_method": payment,
        "date_format": fmt,
        "synthetic": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=24)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    labels = [render(rng, i) for i in range(1, args.n + 1)]
    (OUT / "labels.jsonl").write_text(
        "\n".join(json.dumps(x) for x in labels) + "\n", encoding="utf-8"
    )
    print(f"wrote {len(labels)} synthetic receipts to {OUT}")


if __name__ == "__main__":
    main()
