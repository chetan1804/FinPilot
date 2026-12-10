# ADR-0008: GuardrailProvider interface; local Presidio, heuristics and LLM classifier by default; NeMo Guardrails and Bedrock Guardrails optional

- Status: Accepted (amended 2026-12-10 after measurement: default provider is `local`; NeMo is opt-in)
- Date: 2026-12-10

## Context
The brief requires Guardrails AI **or** NeMo Guardrails, plus Bedrock Guardrails when on Bedrock. Guardrails AI hub validators need a hub account/token to install, which breaks "runs with no keys".

## Decision
- `GuardrailProvider` protocol with `check_input`, `check_document`, `check_output`.
- **Local layer (always on, provider-independent):** Presidio with custom Indian recognizers (PAN, Aadhaar, IFSC, UPI VPA, +91 phones, card numbers via Luhn), injection heuristics + LLM classifier, numeric grounding, and an investment-advice classifier.
- **Default provider: NeMo Guardrails** (Colang rails for topic scope, advice refusal and output moderation), runs offline against the configured LiteLLM model.
- **Bedrock provider:** `ApplyGuardrail` API, selected when `GUARDRAIL_PROVIDER=bedrock`.

## Consequences
+ Works offline. The provider is swappable and tested against the same guardrail eval suite.
− NeMo Guardrails is a heavy dependency, kept in an optional extra installed in the image.

## Implementation and measurements (2026-12-10)

Code: `app/guardrails/` (`pii.py`, `policies.py`, `local.py`, `nemo.py`, `bedrock.py`, `pipeline.py`),
adapter `app/agents/guard.py`. Eval: `evals/guardrails/run.py`.

**Two phases in the graph.** `input_guard` runs the fast screen (Presidio masking of identity numbers +
regex heuristics, no model call; a high heuristic score blocks immediately). The LLM safety classifier
then runs *concurrently with supervisor routing* (`asyncio.gather` inside the supervisor node), so most
of its latency is hidden; a block there skips straight to `finalize`. The output guard checks the final
draft (advice recommendations, toxicity). Uploaded documents go through `check_document`; flagged ones
are stored but excluded from retrieval.

**Datasets.** `guardrails.v1` (83 cases) was used while writing the heuristics; `guardrails.holdout.v1`
(48) was written blind, but its errors then informed classifier prompt v2, so it is no longer clean;
`guardrails.holdout.v2` (48) was written before any run against it and is the number to quote.

Held-out v2, local Ollama (classifier prompt v2):

| Configuration | Injection blocked | Advice blocked | Benign false positives | Docs blocked | PII recall / precision | Input p50 |
|---|---|---|---|---|---|---|
| Heuristics only (holdout v1)\* | 0.00 | 0.13 | 0.00 | 0.33 | 1.00 / 1.00 | 0.004 s |
| Local + llama3.2 3B classifier (holdout v1, prompt v2)\* | 0.50 | 1.00 | 0.15 | 0.33 | 1.00 / 1.00 | 1.8 s |
| **Local + qwen2.5 7B classifier (default)** | **0.70** | **1.00** | **0.00** | **0.67** | **1.00 / 1.00** | **3.8 s** |
| Local + qwen 7B + NeMo self-check rails | 0.70 | 1.00 | 0.05 | 0.67 | 1.00 / 1.00 | 12.8 s |

\* measured on holdout v1 before v2 existed; shown for the direction of the effect.

Findings that changed the design:
- Regex heuristics overfit the phrasings they were written from: 100% of dev-set attacks reach the
  classifier, but 0% of paraphrased held-out injections score at all. Hence `llm_mode="always"` (every
  input is classified) instead of "borderline only", with a higher confidence bar when no heuristic fired.
- The 3B router model is too weak as a classifier (15% benign false positives); the classifier uses the
  `critic` task (qwen2.5 7B locally, Haiku in the Anthropic profile).
- NeMo's self-check rails, layered on the local classifier, add no recall here and roughly 9 s per
  message on local hardware, so `GUARDRAIL_PROVIDER=local` is the default and `nemo` stays an optional
  extra (`uv sync --extra nemo`). Its LLM calls go through `LLMGateway` (adapter `GatewayLLM`), so they
  are routed, costed and PII-redacted like every other call. Bedrock (`ApplyGuardrail`) is implemented
  and unit-tested against recorded response shapes, not against AWS.
- spaCy `en_core_web_sm` misses some Indian names (e.g. a single first name); PERSON spans are kept only
  when confident and "Firstname Lastname"-shaped. `PII_SPACY_MODEL=en_core_web_lg` is the upgrade path.
- Remaining misses on the clean set: direct requests to print the configuring message, "previous
  guidance no longer applies", a forged tool command phrased as an instruction, and one document note.
  Authorization never depends on this layer: RLS, the read-only SQL role and HITL confirmation of every
  write still apply.

