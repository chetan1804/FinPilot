"""OpenTelemetry tracing: HTTP requests, agent nodes, tool calls and LLM calls as one trace.

Off unless an exporter is configured: ``OTEL_EXPORTER_OTLP_ENDPOINT`` (any OTLP/HTTP collector:
Jaeger, Tempo, Honeycomb, Grafana) or Langfuse keys (``LANGFUSE_PUBLIC_KEY``/``SECRET_KEY``;
Langfuse ingests OTLP natively at ``<host>/api/public/otel``). Spans carry metadata only -- task,
model, tokens, cost, latency, outcome -- never prompt or answer text, so no PII is exported.
LLM spans use the OpenTelemetry GenAI semantic-convention attribute names.
"""

from __future__ import annotations

import base64
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from opentelemetry.trace import Span, Status, StatusCode

from app.core.logging import get_logger
from app.core.settings import Settings

log = get_logger(__name__)
tracer = trace.get_tracer("finpilot")
_configured = False


def _exporter(settings: Settings) -> Any | None:
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    if settings.langfuse_public_key and settings.langfuse_secret_key:
        token = base64.b64encode(
            f"{settings.langfuse_public_key}:{settings.langfuse_secret_key.get_secret_value()}".encode()
        ).decode()
        return OTLPSpanExporter(
            endpoint=f"{settings.langfuse_host.rstrip('/')}/api/public/otel/v1/traces",
            headers={"Authorization": f"Basic {token}"},
        )
    if settings.otel_exporter_otlp_endpoint:
        return OTLPSpanExporter(
            endpoint=f"{settings.otel_exporter_otlp_endpoint.rstrip('/')}/v1/traces"
        )
    return None


def setup_tracing(
    settings: Settings, app: Any | None = None, service: str = "finpilot-api"
) -> bool:
    """Install the tracer provider (once per process) and instrument FastAPI/httpx."""
    global _configured
    exporter = _exporter(settings)
    if exporter is None:
        return False
    if not _configured:
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(
            resource=Resource.create(
                {"service.name": service, "deployment.environment": settings.env}
            )
        )
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)
        HTTPXClientInstrumentor().instrument()  # type: ignore[no-untyped-call]
        _configured = True
        log.info("tracing.enabled", service=service)
    if app is not None:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz,readyz,metrics")
    return True


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[Span]:
    """A child span; exceptions mark it as an error and propagate."""
    with tracer.start_as_current_span(name, record_exception=True) as s:
        for k, v in attributes.items():
            if v is not None:
                s.set_attribute(k, v if isinstance(v, (str, bool, int, float)) else str(v))
        try:
            yield s
        except Exception as exc:
            s.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            raise
