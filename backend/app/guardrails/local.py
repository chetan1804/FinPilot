"""Always-on local guardrail layer: Presidio PII masking, injection and advice policies, toxicity.

Deterministic first: a high heuristic score blocks with no model call. The LLM classifier
(router model) then runs according to ``llm_mode``:

* ``always`` (default) -- every input/document that the heuristics did not block. Measured on the
  held-out guardrail set, regexes alone catch almost no *paraphrased* attacks, so a classifier
  pass on every message is what actually provides recall. Blocking on a message with no heuristic
  signal needs higher classifier confidence, to keep false positives down.
* ``borderline`` -- only when a heuristic scored in [BORDERLINE, BLOCK): cheaper, lower recall.
* ``off`` -- heuristics only.

If the classifier is unavailable the heuristic verdict stands (fail-open below BLOCK: authorization
never depends on this layer -- RLS, the read-only SQL role and HITL confirmation do that).
"""

from __future__ import annotations

import asyncio
import re
from typing import Literal

from app.core.logging import get_logger
from app.guardrails.base import (
    ADVICE_MESSAGE,
    INJECTION_MESSAGE,
    OUTPUT_MESSAGE,
    GuardResult,
    SafetyLabel,
    Stage,
    Violation,
)
from app.guardrails.pii import PiiRedactor
from app.guardrails.policies import (
    BLOCK,
    BORDERLINE,
    PolicyScore,
    advice_output_score,
    advice_score,
    injection_score,
    toxicity_score,
)
from app.llm.budget import CallContext
from app.llm.gateway import LLMGateway, LLMUnavailableError, StructuredOutputError
from app.prompts import render_prompt

log = get_logger(__name__)

CLASSIFIER_MIN_CONFIDENCE = 0.6  # with a heuristic signal
CLASSIFIER_MIN_CONFIDENCE_UNSIGNALLED = 0.8  # with none (``always`` mode)
LlmMode = Literal["always", "borderline", "off"]
DOC_WINDOW = 300  # chars of context around each heuristic hit sent to the classifier


class LocalGuardrails:
    name = "local"

    def __init__(
        self,
        redactor: PiiRedactor | None,
        gateway: LLMGateway | None = None,
        *,
        llm_mode: LlmMode = "always",
        classifier_task: str = "router",
    ) -> None:
        self.redactor = redactor
        self.gateway = gateway
        self.llm_mode: LlmMode = llm_mode if gateway is not None else "off"
        self.classifier_task = classifier_task

    # ------------------------------------------------------------------ input

    async def check_input(
        self, text: str, ctx: CallContext | None = None, *, llm: bool = True
    ) -> GuardResult:
        """PII masking + heuristics (+ the LLM classifier unless ``llm=False``)."""
        violations: list[Violation] = []
        redacted = text
        if self.redactor is not None:
            redacted, findings = await asyncio.to_thread(self.redactor.mask_sensitive, text)
            violations += [
                Violation(f"pii:{f.entity}", "input", f.score, blocking=False) for f in findings
            ]
        inj, adv = injection_score(redacted), advice_score(redacted)
        verdict = await self._decide(redacted, inj, adv, "input", ctx, llm=llm)
        if verdict is not None:
            violations.append(verdict)
            return GuardResult(False, violations, redacted, _input_message(verdict))
        return GuardResult(True, violations, redacted)

    async def classify_input(self, text: str, ctx: CallContext | None = None) -> GuardResult:
        """The LLM phase alone, for text already screened by ``check_input(llm=False)``."""
        verdict = await self._decide(text, injection_score(text), advice_score(text), "input", ctx)
        if verdict is not None:
            return GuardResult(False, [verdict], text, _input_message(verdict))
        return GuardResult(True, redacted_text=text)

    async def _decide(
        self,
        text: str,
        inj: PolicyScore,
        adv: PolicyScore,
        stage: Stage,
        ctx: CallContext | None,
        *,
        llm: bool = True,
    ) -> Violation | None:
        for rule, score in (("prompt_injection", inj), ("investment_advice", adv)):
            if score.score >= BLOCK:
                return Violation(rule, stage, score.score, ",".join(score.rules))
        if not llm:
            return None
        borderline = [
            (rule, s)
            for rule, s in (("prompt_injection", inj), ("investment_advice", adv))
            if s.score >= BORDERLINE
        ]
        if self.llm_mode == "off" or (self.llm_mode == "borderline" and not borderline):
            return None
        rules = [r for _, s in borderline for r in s.rules]
        label = await self._classify(text, rules, document=stage == "document", ctx=ctx)
        floor = CLASSIFIER_MIN_CONFIDENCE if borderline else CLASSIFIER_MIN_CONFIDENCE_UNSIGNALLED
        if label is None or label.label == "safe" or label.confidence < floor:
            return None
        if stage == "document" and label.label != "prompt_injection":
            return None
        best = max((s.score for _, s in borderline), default=0.0)
        return Violation(label.label, stage, best, f"{','.join(rules)}; llm: {label.reason}",
                         source="llm")  # fmt: skip

    async def _classify(
        self, text: str, rules: list[str], *, document: bool, ctx: CallContext | None
    ) -> SafetyLabel | None:
        if self.llm_mode == "off" or self.gateway is None:
            return None
        prompt = render_prompt("guardrails/classify", text=text[:4000], rules=rules,
                               document=document)  # fmt: skip
        try:
            return await self.gateway.structured(
                self.classifier_task,
                [{"role": "user", "content": prompt}],
                SafetyLabel,
                ctx=(ctx or CallContext()).child("guardrails"),
                temperature=0.0,
            )
        except (LLMUnavailableError, StructuredOutputError) as exc:
            log.warning("guardrails.classifier_unavailable", error=str(exc)[:200])
            return None

    # ------------------------------------------------------------------ documents

    async def check_document(self, text: str, ctx: CallContext | None = None) -> GuardResult:
        inj = injection_score(text, document=True)
        if inj.score >= BLOCK:
            v = Violation("prompt_injection", "document", inj.score, ",".join(inj.rules))
            return GuardResult(False, [v])
        excerpt = _hit_windows(text) if inj.rules else text[:4000]
        verdict = await self._decide(excerpt, inj, PolicyScore(), "document", ctx)
        if verdict is not None:
            return GuardResult(False, [verdict])
        return GuardResult(True)

    async def flag_document(self, text: str) -> bool:
        """`IngestService` hook: True if the document must be excluded from retrieval."""
        return not (await self.check_document(text)).allowed

    # ------------------------------------------------------------------ output

    async def check_output(self, text: str, ctx: CallContext | None = None) -> GuardResult:
        tox = toxicity_score(text)
        if tox.score >= 0.5:
            v = Violation("toxicity", "output", tox.score, ",".join(tox.rules))
            return GuardResult(False, [v], message=OUTPUT_MESSAGE)
        adv = advice_output_score(text)
        if adv.score >= BLOCK:
            v = Violation("investment_advice", "output", adv.score, ",".join(adv.rules))
            return GuardResult(False, [v], message=ADVICE_MESSAGE)
        return GuardResult(True, redacted_text=text)


def _input_message(v: Violation) -> str:
    return ADVICE_MESSAGE if v.rule == "investment_advice" else INJECTION_MESSAGE


def _hit_windows(text: str) -> str:
    """The parts of a long document around heuristic hits (what the classifier needs to see)."""
    from app.guardrails.policies import DOCUMENT_RULES, INJECTION_RULES

    spans = [
        (max(0, m.start() - DOC_WINDOW), min(len(text), m.end() + DOC_WINDOW))
        for _, pattern, _ in INJECTION_RULES + DOCUMENT_RULES
        for m in pattern.finditer(text)
    ]
    merged: list[list[int]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return "\n…\n".join(re.sub(r"\s+", " ", text[s:e]) for s, e in merged) or text[:4000]
