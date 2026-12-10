"""Amazon Bedrock Guardrails provider (``GUARDRAIL_PROVIDER=bedrock``).

Calls the standalone ``ApplyGuardrail`` API, so it works whichever model generates the answer.
Configure the guardrail (denied topics such as investment advice, prompt-attack filter, PII
masking) in AWS; see docs/deploy/aws.md. Credentials come from the standard AWS chain.
"""

from __future__ import annotations

from typing import Any

from app.core.logging import get_logger
from app.guardrails.base import ADVICE_MESSAGE, OUTPUT_MESSAGE, GuardResult, Violation
from app.llm.budget import CallContext

log = get_logger(__name__)


class BedrockGuardrails:
    name = "bedrock"

    def __init__(
        self, guardrail_id: str, version: str = "DRAFT", region: str = "ap-south-1",
        client: Any | None = None,
    ) -> None:  # fmt: skip
        self.guardrail_id = guardrail_id
        self.version = version
        self.region = region
        self._client = client  # injected in tests

    async def _apply(self, source: str, text: str) -> dict[str, Any]:
        if self._client is not None:
            return dict(await self._client.apply_guardrail(**self._request(source, text)))
        from aiobotocore.session import get_session

        async with get_session().create_client("bedrock-runtime", region_name=self.region) as c:
            return dict(await c.apply_guardrail(**self._request(source, text)))

    def _request(self, source: str, text: str) -> dict[str, Any]:
        return {
            "guardrailIdentifier": self.guardrail_id,
            "guardrailVersion": self.version,
            "source": source,
            "content": [{"text": {"text": text}}],
        }

    @staticmethod
    def _violations(resp: dict[str, Any], stage: Any) -> list[Violation]:
        out: list[Violation] = []
        for a in resp.get("assessments", []):
            topics = a.get("topicPolicy", {}).get("topics", [])
            filters = a.get("contentPolicy", {}).get("filters", [])
            pii = a.get("sensitiveInformationPolicy", {}).get("piiEntities", [])
            out += [Violation(f"topic:{t.get('name')}", stage, source="bedrock") for t in topics]
            out += [
                Violation(f"content:{f.get('type')}", stage, source="bedrock")
                for f in filters
                if f.get("action") == "BLOCKED"
            ]
            out += [
                Violation(f"pii:{p.get('type')}", stage, blocking=False, source="bedrock")
                for p in pii
            ]
        return out

    async def check_input(self, text: str, ctx: CallContext | None = None) -> GuardResult:
        resp = await self._apply("INPUT", text)
        return self._result(resp, text, "input")

    async def check_document(self, text: str, ctx: CallContext | None = None) -> GuardResult:
        resp = await self._apply("INPUT", text[:25_000])
        return self._result(resp, text, "document")

    async def check_output(self, text: str, ctx: CallContext | None = None) -> GuardResult:
        resp = await self._apply("OUTPUT", text)
        return self._result(resp, text, "output")

    def _result(self, resp: dict[str, Any], text: str, stage: Any) -> GuardResult:
        violations = self._violations(resp, stage)
        outputs = resp.get("outputs") or []
        masked = outputs[0].get("text", text) if outputs else text
        if resp.get("action") != "GUARDRAIL_INTERVENED":
            return GuardResult(True, violations, text)
        if any(v.blocking for v in violations):
            topic = any(v.rule.startswith("topic:") for v in violations)
            message = OUTPUT_MESSAGE if stage == "output" else (ADVICE_MESSAGE if topic else masked)
            return GuardResult(False, violations, masked, message)
        return GuardResult(True, violations, masked)  # PII masking only: continue with masked text
