"""OpenTelemetry setup for the API and Celery processes.

Telemetry is optional. A failed exporter or a disabled flag leaves the
application running. Spans never include file bytes, tokens, or presigned URLs.
"""

import logging
import os
from contextlib import contextmanager
from functools import wraps

logger = logging.getLogger(__name__)

_enabled = False
_ready = False
_instrumented = False
_api_provider = None
_channels_provider = None


def _env_enabled() -> bool:
    raw = os.environ.get("OTEL_ENABLED", "true").strip().lower()
    if raw in {"0", "false", "no", "off"}:
        return False
    if os.environ.get("OTEL_SDK_DISABLED", "").strip().lower() in {"1", "true", "yes", "on"}:
        return False
    return True


def _sampler():
    from opentelemetry.sdk.trace.sampling import (
        ALWAYS_OFF,
        ALWAYS_ON,
        ParentBased,
        TraceIdRatioBased,
    )

    name = os.environ.get("OTEL_TRACES_SAMPLER", "parentbased_traceidratio")
    try:
        ratio = float(os.environ.get("OTEL_TRACES_SAMPLER_ARG", "1.0"))
    except ValueError:
        ratio = 1.0
    ratio = min(max(ratio, 0.0), 1.0)
    choices = {
        "always_on": ALWAYS_ON,
        "always_off": ALWAYS_OFF,
        "traceidratio": TraceIdRatioBased(ratio),
        "parentbased_always_on": ParentBased(ALWAYS_ON),
        "parentbased_always_off": ParentBased(ALWAYS_OFF),
        "parentbased_traceidratio": ParentBased(TraceIdRatioBased(ratio)),
    }
    return choices.get(name, ParentBased(TraceIdRatioBased(ratio)))


def _install_provider(provider) -> None:
    import opentelemetry.trace as trace_api
    from opentelemetry.util._once import Once

    trace_api._TRACER_PROVIDER_SET_ONCE = Once()
    trace_api.set_tracer_provider(provider)


def _exporter(span_exporter):
    if span_exporter is not None:
        return span_exporter
    protocol = os.environ.get("OTEL_EXPORTER_OTLP_PROTOCOL", "http/protobuf")
    if protocol != "http/protobuf":
        logger.warning("Unsupported OTLP protocol %s; using http/protobuf", protocol)
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    return OTLPSpanExporter(timeout=5)


def _processor(exporter, span_exporter):
    from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor

    if span_exporter is not None:
        return SimpleSpanProcessor(exporter)
    return BatchSpanProcessor(exporter, schedule_delay_millis=5000, export_timeout_millis=5000)


def _provider(service_name: str, exporter, span_exporter):
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider

    provider = TracerProvider(
        resource=Resource.create({"service.name": service_name}),
        sampler=_sampler(),
    )
    provider.add_span_processor(_processor(exporter, span_exporter))
    return provider


_INSTRUMENTORS = None


def _instrumentor_types():
    global _INSTRUMENTORS
    if _INSTRUMENTORS is None:
        from opentelemetry.instrumentation.celery import CeleryInstrumentor
        from opentelemetry.instrumentation.django import DjangoInstrumentor
        from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor
        from opentelemetry.instrumentation.redis import RedisInstrumentor
        from opentelemetry.instrumentation.urllib3 import URLLib3Instrumentor

        _INSTRUMENTORS = (
            DjangoInstrumentor,
            PsycopgInstrumentor,
            RedisInstrumentor,
            CeleryInstrumentor,
            URLLib3Instrumentor,
        )
    return _INSTRUMENTORS


def _instrument(*, force: bool = False) -> None:
    global _instrumented
    if _instrumented and not force:
        return
    if force and _instrumented:
        for instrumentor in _instrumentor_types():
            try:
                instrumentor().uninstrument()
            except Exception:
                logger.exception("OpenTelemetry uninstrument %s failed", instrumentor.__name__)
    for instrumentor in _instrumentor_types():
        try:
            instrumentor().instrument()
        except Exception:
            logger.exception("OpenTelemetry instrumentor %s failed", instrumentor.__name__)
    _instrumented = True


def setup_telemetry(*, force: bool = False, span_exporter=None) -> None:
    """Start tracing. Pass an in-memory exporter from tests."""
    global _enabled, _ready, _api_provider, _channels_provider
    if _ready and not force:
        return
    if span_exporter is None and not _env_enabled():
        _enabled = False
        _ready = True
        return
    try:
        exporter = _exporter(span_exporter)
        service_name = os.environ.get("OTEL_SERVICE_NAME", "dms-api")
        _api_provider = _provider(service_name, exporter, span_exporter)
        _channels_provider = _provider("dms-channels", exporter, span_exporter)
        _install_provider(_api_provider)
        _instrument(force=force)
        _enabled = True
        _ready = True
        import atexit

        atexit.register(shutdown_telemetry)
    except Exception:
        _enabled = False
        _ready = True
        logger.exception("OpenTelemetry setup failed; continuing without traces")


def reset_telemetry() -> None:
    """Drop exporters and instrumentation. Used by tests."""
    global _enabled, _ready, _instrumented
    _enabled = False
    _ready = False
    if _instrumented:
        for instrumentor in _instrumentor_types():
            try:
                instrumentor().uninstrument()
            except Exception:
                logger.exception("OpenTelemetry uninstrument %s failed", instrumentor.__name__)
        _instrumented = False
    shutdown_telemetry()


def shutdown_telemetry() -> None:
    for provider in (_api_provider, _channels_provider):
        if provider is not None:
            try:
                provider.shutdown()
            except Exception:
                logger.exception("OpenTelemetry shutdown failed")


@contextmanager
def span(name: str, attributes: dict | None = None, *, context=None, channels: bool = False):
    if not _enabled:
        yield None
        return
    from opentelemetry import trace
    from opentelemetry.trace import Status, StatusCode

    if channels and _channels_provider is not None:
        tracer = _channels_provider.get_tracer("dms.channels")
    else:
        tracer = trace.get_tracer("dms.application")
    kwargs = {}
    if context is not None:
        kwargs["context"] = context
    with tracer.start_as_current_span(name, **kwargs) as current:
        _apply(current, attributes)
        try:
            yield current
        except Exception as exc:
            current.record_exception(exc)
            current.set_status(Status(StatusCode.ERROR))
            raise


def set_span_attributes(attributes: dict) -> None:
    if not _enabled:
        return
    from opentelemetry import trace

    _apply(trace.get_current_span(), attributes)


def _apply(current, attributes: dict | None) -> None:
    if attributes is None or not getattr(current, "is_recording", lambda: False)():
        return
    for key, value in attributes.items():
        if isinstance(value, (bool, int, float, str)):
            current.set_attribute(key, value)


def traced(name: str, attributes: dict | None = None):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            with span(name, attributes):
                return func(*args, **kwargs)

        return wrapper

    return decorator


def inject_context(carrier: dict) -> None:
    if not _enabled:
        return
    from opentelemetry.propagate import inject

    inject(carrier)


def extract_context(carrier: dict):
    if not _enabled or not carrier:
        return None
    from opentelemetry.propagate import extract

    return extract(carrier)


class TraceContextFilter(logging.Filter):
    """Add trace identifiers already present on the current span."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.service_name = os.environ.get("OTEL_SERVICE_NAME", "dms-api")
        record.otelTraceID = "-"
        record.otelSpanID = "-"
        try:
            from opentelemetry import trace

            context = trace.get_current_span().get_span_context()
            if context.is_valid:
                record.otelTraceID = format(context.trace_id, "032x")
                record.otelSpanID = format(context.span_id, "016x")
        except Exception:
            return True
        return True
