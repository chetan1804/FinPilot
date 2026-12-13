"""LLMGateway with litellm mocked: routing/fallback, structured repair, redaction, budgets,
tool-call parsing, usage recording, config loading."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import litellm
import pytest
from pydantic import BaseModel

from app.llm.budget import BudgetExceededError, CallContext, RequestBudget
from app.llm.config import ModelsConfig, ModelSpec, load_models_config
from app.llm.gateway import (
    LLMGateway,
    LLMUnavailableError,
    StructuredOutputError,
    UsageRecord,
    extract_json,
)

REPO_CONFIG = Path(__file__).resolve().parents[3] / "config" / "models.yaml"


def _resp(
    content: str = "", tool_calls: list[Any] | None = None, tokens: tuple[int, int] = (10, 5)
) -> Any:
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message, finish_reason="stop")],
        usage=SimpleNamespace(prompt_tokens=tokens[0], completion_tokens=tokens[1]),
    )


class FakeLiteLLM:
    def __init__(self, script: list[Any]) -> None:
        self.script = list(script)
        self.calls: list[dict[str, Any]] = []

    async def acompletion(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class Sink:
    def __init__(self) -> None:
        self.records: list[UsageRecord] = []

    async def record(self, record: UsageRecord) -> None:
        self.records.append(record)


class Upper:
    def redact(self, text: str) -> str:
        return text.replace("9876543210", "<PHONE>")


def _config(*models: str) -> ModelsConfig:
    return ModelsConfig(
        profile="test",
        tasks={
            "analysis": [ModelSpec(model=m) for m in models],
            "embeddings": [ModelSpec(model="ollama/nomic-embed-text")],
        },
    )


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeLiteLLM:
    f = FakeLiteLLM([])
    monkeypatch.setattr(litellm, "acompletion", f.acompletion)
    return f


async def test_falls_back_to_next_model_and_records_both(fake: FakeLiteLLM) -> None:
    fake.script = [RuntimeError("rate limited"), _resp("hello")]
    sink = Sink()
    gw = LLMGateway(_config("anthropic/a", "ollama_chat/b"), sink=sink)
    result = await gw.complete("analysis", [{"role": "user", "content": "hi"}])
    assert result.text == "hello" and result.model == "ollama_chat/b"
    assert [c["model"] for c in fake.calls] == ["anthropic/a", "ollama_chat/b"]
    assert [(r.model, r.success) for r in sink.records] == [
        ("anthropic/a", False),
        ("ollama_chat/b", True),
    ]
    assert sink.records[1].prompt_tokens == 10


async def test_all_models_failing_raises(fake: FakeLiteLLM) -> None:
    fake.script = [RuntimeError("a"), RuntimeError("b")]
    gw = LLMGateway(_config("x/a", "x/b"))
    with pytest.raises(LLMUnavailableError, match=r"x/a.*x/b"):
        await gw.complete("analysis", [{"role": "user", "content": "hi"}])


async def test_unknown_task_is_a_config_error(fake: FakeLiteLLM) -> None:
    with pytest.raises(KeyError, match="no models configured"):
        await LLMGateway(_config("x/a")).complete("router", [])


async def test_redaction_only_for_non_local_models(fake: FakeLiteLLM) -> None:
    fake.script = [_resp("ok"), _resp("ok")]
    msg: list[dict[str, Any]] = [
        {"role": "user", "content": "call me on 9876543210"},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "9876543210"},
                {"type": "image_url", "image_url": {"url": "x"}},
            ],
        },
    ]
    await LLMGateway(_config("anthropic/a"), redactor=Upper()).complete("analysis", msg)
    await LLMGateway(_config("ollama_chat/a"), redactor=Upper()).complete("analysis", msg)
    remote, local = fake.calls
    assert remote["messages"][0]["content"] == "call me on <PHONE>"
    assert remote["messages"][1]["content"][0]["text"] == "<PHONE>"
    assert remote["messages"][1]["content"][1]["type"] == "image_url"
    assert local["messages"][0]["content"] == "call me on 9876543210"
    assert msg[0]["content"] == "call me on 9876543210"  # caller's list untouched


class Verdict(BaseModel):
    category: str
    confidence: float


async def test_structured_output_repairs_once(fake: FakeLiteLLM) -> None:
    fake.script = [
        _resp('Sure! {"category": "Food"}'),
        _resp('```json\n{"category": "Food", "confidence": 0.9}\n```'),
    ]
    gw = LLMGateway(_config("ollama_chat/a"))
    out = await gw.structured("analysis", [{"role": "user", "content": "classify"}], Verdict)
    assert out == Verdict(category="Food", confidence=0.9)
    second = fake.calls[1]["messages"]
    assert second[-1]["role"] == "user" and "That was invalid" in second[-1]["content"]
    assert second[-2] == {"role": "assistant", "content": 'Sure! {"category": "Food"}'}
    assert fake.calls[0]["response_format"]["json_schema"]["name"] == "Verdict"
    assert '"confidence"' in fake.calls[0]["messages"][0]["content"]


async def test_structured_output_gives_up(fake: FakeLiteLLM) -> None:
    fake.script = [_resp("nope"), _resp("still nope")]
    with pytest.raises(StructuredOutputError, match="Verdict"):
        await LLMGateway(_config("ollama_chat/a")).structured(
            "analysis", [{"role": "user", "content": "x"}], Verdict
        )


async def test_tool_calls_are_parsed(fake: FakeLiteLLM) -> None:
    call = SimpleNamespace(
        id="call_1",
        type="function",
        function=SimpleNamespace(
            name="get_spending_summary", arguments=json.dumps({"group_by": "merchant"})
        ),
    )
    fake.script = [_resp("", tool_calls=[call])]
    tools = [{"type": "function", "function": {"name": "get_spending_summary", "parameters": {}}}]
    result = await LLMGateway(_config("ollama_chat/a")).complete(
        "analysis", [{"role": "user", "content": "x"}], tools=tools, tool_choice="auto"
    )
    assert fake.calls[0]["tools"] == tools and fake.calls[0]["tool_choice"] == "auto"
    (tc,) = result.tool_calls
    assert (tc.id, tc.name, tc.arguments) == (
        "call_1",
        "get_spending_summary",
        {"group_by": "merchant"},
    )
    assistant = result.assistant_message()
    assert assistant["role"] == "assistant" and assistant["tool_calls"][0]["id"] == "call_1"


async def test_budget_counts_calls_and_blocks(fake: FakeLiteLLM) -> None:
    fake.script = [_resp("a", tokens=(40, 10)), _resp("b", tokens=(40, 10))]
    budget = RequestBudget(max_tokens=60, max_llm_calls=5)
    ctx = CallContext(budget=budget)
    gw = LLMGateway(_config("ollama_chat/a"))
    await gw.complete("analysis", [{"role": "user", "content": "1"}], ctx=ctx)
    await gw.complete("analysis", [{"role": "user", "content": "2"}], ctx=ctx.child("critic"))
    assert budget.tokens == 100 and budget.llm_calls == 2
    with pytest.raises(BudgetExceededError, match="token"):
        await gw.complete("analysis", [{"role": "user", "content": "3"}], ctx=ctx)
    assert len(fake.calls) == 2


async def test_failing_usage_sink_does_not_break_calls(fake: FakeLiteLLM) -> None:
    class Broken:
        async def record(self, record: UsageRecord) -> None:
            raise RuntimeError("db down")

    fake.script = [_resp("fine")]
    out = await LLMGateway(_config("ollama_chat/a"), sink=Broken()).complete(
        "analysis", [{"role": "user", "content": "x"}]
    )
    assert out.text == "fine"


async def test_embeddings(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    async def aembedding(input: list[str], **kwargs: Any) -> Any:
        seen.append(input)
        return SimpleNamespace(data=[{"embedding": [float(len(t))]} for t in input])

    monkeypatch.setattr(litellm, "aembedding", aembedding)
    vectors = await LLMGateway(_config("ollama_chat/a")).embed(["a", "bb", "ccc"], batch_size=2)
    assert vectors == [[1.0], [2.0], [3.0]] and seen == [["a", "bb"], ["ccc"]]
    assert await LLMGateway(_config("ollama_chat/a")).embed([]) == []


def test_extract_json() -> None:
    assert extract_json('noise {"a": [1, 2]} trailing') == {"a": [1, 2]}
    assert extract_json("```json\n[1]\n```") == [1]
    with pytest.raises(ValueError, match="Expecting value"):
        extract_json("no json here")


@pytest.mark.parametrize(
    "profile",
    ["local", "anthropic", "claude", "openai", "openai-mini", "bedrock", "gemini", "groq"],
)
def test_repo_profiles_cover_core_tasks(profile: str) -> None:
    cfg = load_models_config(REPO_CONFIG, profile)
    for task in ("router", "analysis", "critic", "judge", "embeddings"):
        assert cfg.chain(task), f"{profile}: {task}"
    if profile == "local":
        assert all(s.is_local for t in cfg.tasks.values() for s in t)


async def test_claude_specs_send_no_sampling_or_response_format(fake: FakeLiteLLM) -> None:
    """Current Claude models reject a non-default temperature and the JSON format LiteLLM sends;
    the claude profile leaves both out and keeps the schema in the prompt."""
    fake.script = [_resp('{"category": "Food", "confidence": 0.9}')]
    spec = load_models_config(REPO_CONFIG, "claude").chain("router")[0]
    cfg = ModelsConfig(profile="test", tasks={"analysis": [spec]})
    out = await LLMGateway(cfg).structured(
        "analysis", [{"role": "user", "content": "classify"}], Verdict, temperature=0.0
    )
    assert out.category == "Food"
    sent = fake.calls[0]
    assert "temperature" not in sent and "response_format" not in sent
    assert '"confidence"' in sent["messages"][0]["content"]  # the schema is in the prompt
    assert sent["extra_body"] == {
        "thinking": {"type": "disabled"},
        "output_config": {"effort": "low"},
    }


def test_claude_profile_is_haiku_with_local_embeddings() -> None:
    cfg = load_models_config(REPO_CONFIG, "claude")
    chat = [s for task, specs in cfg.tasks.items() if task != "embeddings" for s in specs]
    assert {s.model for s in chat} == {"anthropic/claude-haiku-5-5"}
    assert not any(s.sampling for s in chat) and all(s.structured == "prompt" for s in chat)
    assert all(s.is_local for s in cfg.chain("embeddings"))


def test_openai_mini_profile_needs_no_local_models() -> None:
    """The single-server default: every task on OpenAI, embeddings at the DB's 768 dims."""
    cfg = load_models_config(REPO_CONFIG, "openai-mini")
    assert not any(s.is_local for specs in cfg.tasks.values() for s in specs)
    assert cfg.chain("embeddings")[0].extra_params() == {"dimensions": 768}
    assert all(s.sampling and s.structured == "schema" for s in cfg.chain("router"))


def test_unknown_profile() -> None:
    with pytest.raises(KeyError, match="unknown model profile"):
        load_models_config(REPO_CONFIG, "nope")
