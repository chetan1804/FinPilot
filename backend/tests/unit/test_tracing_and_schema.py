from __future__ import annotations

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode
from pydantic import SecretStr

from app.core.settings import Settings
from app.llm.gateway import require_all
from app.observability import tracing
from app.schemas.documents import ReceiptExtraction


def test_require_all_marks_defaulted_and_nested_fields_required() -> None:
    schema = require_all(ReceiptExtraction.model_json_schema())
    assert {"date", "date_confidence", "merchant_confidence"} <= set(schema["required"])
    line = schema["$defs"]["ReceiptLine"]
    assert set(line["required"]) == {"description", "amount"}
    # nullable stays nullable: requiring a key does not forbid null
    assert {"type": "null"} in schema["properties"]["date"]["anyOf"]


def test_exporter_selection() -> None:
    assert tracing._exporter(Settings(env="test")) is None
    otlp = tracing._exporter(Settings(env="test", otel_exporter_otlp_endpoint="http://otel:4318/"))
    assert otlp is not None and otlp._endpoint == "http://otel:4318/v1/traces"
    lf = tracing._exporter(
        Settings(
            env="test",
            otel_exporter_otlp_endpoint="http://ignored:4318",
            langfuse_public_key="pk-lf-1",
            langfuse_secret_key=SecretStr("sk-lf-1"),
            langfuse_host="https://lf.example.com/",
        )
    )
    assert lf is not None and lf._endpoint == "https://lf.example.com/api/public/otel/v1/traces"
    headers = {k.lower(): v for k, v in dict(lf._client._headers).items()}
    assert headers["authorization"].startswith("Basic ")


def test_setup_is_a_no_op_without_an_exporter() -> None:
    assert tracing.setup_tracing(Settings(env="test")) is False


def test_span_records_attributes_and_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(tracing, "tracer", provider.get_tracer("test"))

    with tracing.span("tool demo", **{"finpilot.tool": "demo", "skipped": None, "n": 3}):
        pass
    with pytest.raises(ValueError, match="x"), tracing.span("boom"):
        raise ValueError("x")

    ok, failed = exporter.get_finished_spans()
    assert ok.attributes == {"finpilot.tool": "demo", "n": 3}
    assert failed.status.status_code is StatusCode.ERROR
    assert failed.events and failed.events[0].name == "exception"
    assert trace.get_tracer_provider() is not provider  # the global provider is untouched
