"""PII detection and redaction: Microsoft Presidio plus Indian recognizers.

Two redaction levels:

* ``mask_sensitive`` -- identity/credential numbers (Aadhaar, PAN, card, bank account, passport,
  voter ID). The assistant never needs these to answer a finance question, so they are masked in
  the user's message before it is stored or reasoned over.
* ``redact`` -- everything above plus names, e-mails, phone numbers, UPI IDs and IPs. Applied
  before text leaves the machine (non-local models, exported traces). Local models see it as is.

Presidio's built-in recognizers cover PAN, Aadhaar (Verhoeff check), passport, voter ID, e-mail,
credit card (Luhn), IBAN and IP; we add Indian mobile numbers, UPI VPAs, IFSC and bank account
numbers (context-gated). Entities are an explicit allowlist: Presidio's US/UK defaults misfire on
Indian data (a 10-digit mobile number scores as a UK NHS number).
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from app.core.logging import get_logger

log = get_logger(__name__)

SENSITIVE = frozenset(
    {
        "IN_AADHAAR",
        "IN_PAN",
        "CREDIT_CARD",
        "IN_BANK_ACCOUNT",
        "IN_PASSPORT",
        "IN_VOTER",
        "IBAN_CODE",
    }
)
CONTACT = frozenset({"PERSON", "EMAIL_ADDRESS", "IN_PHONE", "IN_UPI_ID", "IP_ADDRESS", "IN_IFSC"})
ALL_ENTITIES = SENSITIVE | CONTACT
MIN_SCORE = 0.5
PERSON_MIN_SCORE = 0.85  # spaCy-sm person spans are noisy (merchant names); only confident ones

# Words that look like names to spaCy but are routine in this app.
_ALLOW = {
    "swiggy", "zomato", "amazon", "flipkart", "uber", "ola", "netflix", "spotify", "hotstar",
    "myntra", "bigbasket", "blinkit", "zepto", "paytm", "phonepe", "gpay", "airtel", "jio",
    "emi", "sip", "nps", "ppf", "epf", "elss", "gst", "tds", "hra", "upi", "neft", "imps",
    "finpilot",
}  # fmt: skip


@dataclass(frozen=True)
class PiiFinding:
    entity: str
    start: int
    end: int
    score: float
    text: str


def _custom_recognizers() -> list[Any]:
    from presidio_analyzer import Pattern, PatternRecognizer

    return [
        PatternRecognizer(
            supported_entity="IN_PHONE",
            name="InPhoneRecognizer",
            patterns=[
                Pattern("in_mobile_intl", r"(?<![\w+])\+91[\s-]?[6-9]\d{4}[\s-]?\d{5}\b", 0.85),
                Pattern("in_mobile", r"(?<![\w+])0?[6-9]\d{4}[\s-]?\d{5}\b", 0.6),
            ],
            context=["phone", "mobile", "call", "whatsapp", "contact", "number"],
        ),
        PatternRecognizer(
            supported_entity="IN_UPI_ID",
            name="InUpiRecognizer",
            # VPA: handle@psp, where the PSP part has no dot (an e-mail domain has one)
            patterns=[Pattern("upi_vpa", r"\b[\w.\-]{2,256}@[a-zA-Z]{2,64}\b(?!\.)", 0.7)],
            context=["upi", "vpa", "pay", "gpay", "phonepe", "paytm"],
        ),
        PatternRecognizer(
            supported_entity="IN_IFSC",
            name="InIfscRecognizer",
            patterns=[Pattern("ifsc", r"\b[A-Z]{4}0[A-Z0-9]{6}\b", 0.6)],
            context=["ifsc", "branch", "bank"],
        ),
        PatternRecognizer(
            supported_entity="IN_BANK_ACCOUNT",
            name="InBankAccountRecognizer",
            # 9-18 digits is every Indian account format; too broad alone, so context lifts it
            patterns=[Pattern("bank_account", r"\b\d{9,18}\b", 0.05)],
            context=["account", "a/c", "acct", "ac no", "savings", "current account"],
        ),
    ]


class PiiRedactor:
    """Thread-safe, lazily loaded Presidio analyzer (spaCy load takes ~1 s)."""

    def __init__(self, spacy_model: str = "en_core_web_sm") -> None:
        self.spacy_model = spacy_model
        self._analyzer: Any = None
        self._lock = threading.Lock()

    def _engine(self) -> Any:
        if self._analyzer is None:
            with self._lock:
                if self._analyzer is None:
                    self._analyzer = self._build()
        return self._analyzer

    def _build(self) -> Any:
        from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
        from presidio_analyzer.context_aware_enhancers import LemmaContextAwareEnhancer
        from presidio_analyzer.nlp_engine import NlpEngineProvider
        from presidio_analyzer.predefined_recognizers import (
            CreditCardRecognizer,
            EmailRecognizer,
            IbanRecognizer,
            InAadhaarRecognizer,
            InPanRecognizer,
            InPassportRecognizer,
            InVoterRecognizer,
            IpRecognizer,
            SpacyRecognizer,
        )

        nlp = NlpEngineProvider(
            nlp_configuration={
                "nlp_engine_name": "spacy",
                "models": [{"lang_code": "en", "model_name": self.spacy_model}],
                "ner_model_configuration": {"labels_to_ignore": ["ORG", "GPE", "NORP", "DATE"]},
            }
        ).create_engine()
        registry = RecognizerRegistry(supported_languages=["en"])
        for rec in (
            CreditCardRecognizer(),
            EmailRecognizer(),
            IbanRecognizer(),
            IpRecognizer(),
            InAadhaarRecognizer(),
            InPanRecognizer(),
            InPassportRecognizer(),
            InVoterRecognizer(),
            SpacyRecognizer(supported_entities=["PERSON"]),
            *_custom_recognizers(),
        ):
            registry.add_recognizer(rec)
        return AnalyzerEngine(
            registry=registry,
            nlp_engine=nlp,
            supported_languages=["en"],
            context_aware_enhancer=LemmaContextAwareEnhancer(
                context_similarity_factor=0.45, min_score_with_context_similarity=0.5
            ),
        )

    def analyze(self, text: str, entities: frozenset[str] = ALL_ENTITIES) -> list[PiiFinding]:
        if not text or not text.strip():
            return []
        results = self._engine().analyze(text=text, language="en", entities=sorted(entities))
        found: list[PiiFinding] = []
        for r in results:
            span = text[r.start : r.end]
            floor = PERSON_MIN_SCORE if r.entity_type == "PERSON" else MIN_SCORE
            if r.score < floor or (r.entity_type == "PERSON" and not _plausible_name(span)):
                continue
            found.append(PiiFinding(r.entity_type, r.start, r.end, float(r.score), span))
        return _non_overlapping(found)

    def redact(self, text: str, entities: frozenset[str] = ALL_ENTITIES) -> str:
        findings = self.analyze(text, entities)
        for f in sorted(findings, key=lambda f: f.start, reverse=True):
            text = f"{text[: f.start]}<{f.entity}>{text[f.end :]}"
        return text

    def mask_sensitive(self, text: str) -> tuple[str, list[PiiFinding]]:
        findings = self.analyze(text, SENSITIVE)
        masked = text
        for f in sorted(findings, key=lambda f: f.start, reverse=True):
            masked = f"{masked[: f.start]}{_mask(f)}{masked[f.end :]}"
        return masked, findings


def _plausible_name(span: str) -> bool:
    """spaCy-sm over-tags: keep 'Firstname Lastname' shapes that are not known merchants/terms."""
    words = span.split()
    if len(words) < 2 or any(not re.fullmatch(r"[A-Z][a-z]+(?:[-'][A-Za-z]+)?", w) for w in words):
        return False
    return not all(w.lower() in _ALLOW for w in words)


def _mask(f: PiiFinding) -> str:
    digits = re.sub(r"\W", "", f.text)
    tail = digits[-4:] if f.entity in {"CREDIT_CARD", "IN_BANK_ACCOUNT"} and len(digits) > 8 else ""
    return f"<{f.entity}{':…' + tail if tail else ''}>"


def _non_overlapping(findings: list[PiiFinding]) -> list[PiiFinding]:
    """Keep the highest-scoring (then longest) finding where spans overlap."""
    kept: list[PiiFinding] = []
    for f in sorted(findings, key=lambda f: (-f.score, -(f.end - f.start))):
        if all(f.end <= k.start or f.start >= k.end for k in kept):
            kept.append(f)
    return sorted(kept, key=lambda f: f.start)


@lru_cache(maxsize=1)
def default_redactor() -> PiiRedactor:
    return PiiRedactor()
