"""Sends traces, metrics and logs over OTLP, using OpenTelemetry.

This does nothing unless OTEL_EXPORTER_OTLP_ENDPOINT is set, so local development
and tests need no configuration. The standard OTEL_* variables control the rest,
including OTEL_SDK_DISABLED.

The exporters send from background threads, which don't survive a fork, so
gunicorn calls setup() in each worker. Anything still buffered is sent when the
process exits.

Telemetry leaves our infrastructure, so it holds no names or email addresses on
purpose: people are identified by user ID.
"""

import os
import traceback
from uuid import uuid4

from django.conf import settings
from django.urls import Resolver404, resolve
from loguru import logger
from opentelemetry import logs, metrics, trace
from opentelemetry.logs import SeverityNumber

# Views with a secret in the URL path, which is left out of logs and traces.
# Add the view name of any new one here.
SECRET_PATH_VIEWS = {
    # Anyone with the emailed code can log in
    "accounts:login-email",
}

# Log fields that hold details about people. They stay in stdout, but are not sent.
PERSONAL_LOG_FIELDS = {"email", "row"}

REDACTED = "[redacted]"

# Set once setup() has turned telemetry on
_otel_logger: logs.Logger | None = None


def has_secret_path(request) -> bool:
    if request.resolver_match:
        return request.resolver_match.view_name in SECRET_PATH_VIEWS

    # Not resolved yet, or not at all. A link that has lost its trailing slash
    # matches nothing, and gets redirected with its secret still in the path.
    for path in (request.path_info, f"{request.path_info}/"):
        try:
            return resolve(path).view_name in SECRET_PATH_VIEWS
        except Resolver404:
            pass

    return False


def _scrub_request_span(span, request):
    """Remove query strings, which can hold search terms, and secret paths"""

    attributes = span.attributes or {}

    if "url.query" in attributes:
        span.set_attribute("url.query", REDACTED)

    if has_secret_path(request):
        span.set_attribute("url.path", REDACTED)


def add_trace_ids(record):
    """Loguru patcher that ties each log line to the current span"""

    context = trace.get_current_span().get_span_context()

    if context.is_valid:
        record["extra"]["trace_id"] = trace.format_trace_id(context.trace_id)
        record["extra"]["span_id"] = trace.format_span_id(context.span_id)


def _severity(level: int) -> SeverityNumber:
    for threshold, severity in (
        (50, SeverityNumber.FATAL),
        (40, SeverityNumber.ERROR),
        (30, SeverityNumber.WARN),
        (20, SeverityNumber.INFO),
        (10, SeverityNumber.DEBUG),
    ):
        if level >= threshold:
            return severity

    return SeverityNumber.TRACE


def _attribute(value):
    return value if isinstance(value, str | bool | int | float) else str(value)


def _send_log(message):
    record = message.record
    name = record["name"] or ""

    # Logs written while exporting would be exported in turn, forever
    if name.startswith("opentelemetry") or name == "urllib3.connectionpool":
        return

    attributes = {
        key: REDACTED if key in PERSONAL_LOG_FIELDS else _attribute(value)
        for key, value in record["extra"].items()
        # These are sent as part of the record itself
        if key not in ("trace_id", "span_id")
    }
    attributes["code.function.name"] = f"{name}.{record['function']}"
    attributes["code.line.number"] = record["line"]

    if exception := record["exception"]:
        attributes["exception.type"] = exception.type.__name__
        attributes["exception.message"] = str(exception.value)
        attributes["exception.stacktrace"] = "".join(
            traceback.format_exception(*exception)
        )

    _otel_logger.emit(
        timestamp=int(record["time"].timestamp() * 1_000_000_000),
        severity_number=_severity(record["level"].no),
        severity_text=record["level"].name,
        body=record["message"],
        attributes=attributes,
    )


def add_log_sink(level: int):
    """Send log lines too, if telemetry is on"""

    if _otel_logger:
        logger.add(_send_log, level=level, format="{message}")


def setup():
    """Turn on telemetry, if there is somewhere to send it"""

    global _otel_logger

    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "core.settings")
    # Loading the settings reads .env, and sets up logging
    settings.INSTALLED_APPS

    if (
        _otel_logger
        or not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
        or os.environ.get("OTEL_SDK_DISABLED", "").lower() == "true"
    ):
        return

    # Use the current names for attributes, such as url.path and db.query.text
    os.environ.setdefault("OTEL_SEMCONV_STABILITY_OPT_IN", "http,database")

    # Imported here, so that they are only loaded when in use
    from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
    from opentelemetry.exporter.otlp.proto.http.metric_exporter import (
        OTLPMetricExporter,
    )
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
        OTLPSpanExporter,
    )
    from opentelemetry.instrumentation.django import DjangoInstrumentor
    from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor
    from opentelemetry.instrumentation.requests import RequestsInstrumentor
    from opentelemetry.sdk.logs import LoggerProvider
    from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    resource = Resource.create({"service.instance.id": uuid4().hex})

    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(tracer_provider)

    reader = PeriodicExportingMetricReader(OTLPMetricExporter())
    metrics.set_meter_provider(
        MeterProvider(resource=resource, metric_readers=[reader])
    )

    logger_provider = LoggerProvider(resource=resource)
    logger_provider.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter()))
    logs.set_logger_provider(logger_provider)

    # After the health check, which has to be answered whatever the Host header
    # says, while this middleware rejects hosts that aren't allowed
    health_check = "lb_health_check.middleware.AliveCheck"
    DjangoInstrumentor().instrument(
        request_hook=_scrub_request_span,
        middleware_position=settings.MIDDLEWARE.index(health_check) + 1,
    )
    PsycopgInstrumentor().instrument()
    RequestsInstrumentor().instrument()

    from core.logging import log_level

    _otel_logger = logger_provider.get_logger("core.telemetry")
    add_log_sink(log_level())
