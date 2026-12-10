"""Text normalisation shared by import, categorisation and analytics."""

from __future__ import annotations

import re

_PREFIXES = re.compile(
    r"^(?:upi[-/ ]|pos[-/ ]|ecom[-/ ]|nwd[-/ ]|ach[-/ ]d[-/ ]|imps[-/ ]|neft[-/ ]|rtgs[-/ ]|"
    r"bil[-/ ]|onl[-/ ]|vps[-/ ]|vin[-/ ]|mmt[-/ ]|ib[-/ ]|card[-/ ]|debit card[-/ ]|"
    r"cr[-/ ]|dr[-/ ]|to[-/ ]|by[-/ ])+",
    re.I,
)
_NOISE = re.compile(
    r"(\S+@\S+|\b\d+\b|\b[0-9a-f]{8,}\b|\b(?:ref|txn|utr|order|id|no|bpay|bil)\b[:#]?|"
    r"\b(?:pvt|private|ltd|limited|llp|inc|india|in|com|www)\b|[*#:/_\-.,()]+)",
    re.I,
)
_SPACES = re.compile(r"\s+")


def normalize_merchant(description: str) -> str:
    """Reduce a bank narration to a stable merchant key.

    ``"UPI/SWIGGY*ORDER 12345/swiggy@icici/Food"`` -> ``"swiggy food"`` (lower-case, no ids).
    """
    text = description.strip().lower()
    text = _PREFIXES.sub("", text)
    text = re.sub(r"[/|*]", " ", text)
    text = _NOISE.sub(" ", text)
    text = _SPACES.sub(" ", text).strip()
    words: list[str] = []
    for word in text.split(" "):
        if word and word not in words:
            words.append(word)
    return " ".join(words[:4]) or description.strip().lower()[:60]
