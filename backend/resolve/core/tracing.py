"""OpenTelemetry tracer provider. Exporter chosen by env OTEL_EXPORTER = none | console | otlp."""

from __future__ import annotations

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter

from resolve.core.settings import get_settings

_initialised = False


def init_tracing(service_name: str = "resolve") -> None:
    global _initialised
    if _initialised:
        return
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    exporter_kind = (get_settings().otel_exporter or "none").lower()
    if exporter_kind == "console":
        provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
    elif exporter_kind == "otlp":
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    _initialised = True


def get_tracer(name: str = "resolve") -> trace.Tracer:
    return trace.get_tracer(name)


def current_trace_id() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx and ctx.trace_id else None
