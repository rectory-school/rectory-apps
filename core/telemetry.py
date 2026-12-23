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
from typing import TYPE_CHECKING
from uuid import uuid4

from django.conf import settings
from django.http import HttpRequest
from loguru import logger
from opentelemetry import logs, metrics, trace
from opentelemetry.logs import SeverityNumber

if TYPE_CHECKING:
    from loguru import Message, Record
    from opentelemetry.sdk.trace import Span

# Log fields that hold details about people. They stay in stdout, but are not sent.
PERSONAL_LOG_FIELDS = {"email", "row"}

REDACTED = "[redacted]"

# Set once setup() has turned telemetry on
_otel_logger: logs.Logger | None = None


def _start_request_span(span: Span, request: HttpRequest) -> None:
    """Start timing, and remove query strings, which can hold search terms"""

    from core.instrumentation import start_cpu_timer

    start_cpu_timer(request)

    attributes = span.attributes or {}

    if "url.query" in attributes:
        span.set_attribute("url.query", REDACTED)


def add_trace_ids(record: Record) -> None:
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


def _attribute(value: object) -> str | bool | int | float:
    return value if isinstance(value, str | bool | int | float) else str(value)


def _send_log(message: Message) -> None:
    record = message.record
    name = record["name"] or ""

    # The sink is only added once telemetry is on
    assert _otel_logger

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

    if (exception := record["exception"]) and exception.type:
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


def add_log_sink(level: int) -> None:
    """Send log lines too, if telemetry is on"""

    if _otel_logger:
        logger.add(_send_log, level=level, format="{message}")


def setup() -> None:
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
    from opentelemetry.instrumentation.system_metrics import (
        SystemMetricsInstrumentor,
    )
    from opentelemetry.sdk.logs import LoggerProvider
    from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    from core import instrumentation

    resource = Resource.create({"service.instance.id": uuid4().hex})

    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(instrumentation.CallingCodeProcessor())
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
        request_hook=_start_request_span,
        response_hook=instrumentation.record_cpu_time,
        middleware_position=settings.MIDDLEWARE.index(health_check) + 1,
    )
    PsycopgInstrumentor().instrument()
    RequestsInstrumentor().instrument()
    instrumentation.instrument_template_responses()
    # This process only, as the host's figures mean little from inside a container
    SystemMetricsInstrumentor(
        config={
            "process.cpu.time": ["user", "system"],
            "process.cpu.utilization": None,
            "process.memory.usage": None,
            "process.thread.count": None,
            "cpython.gc.collections": None,
        }
    ).instrument()

    from core.logging import log_level

    _otel_logger = logger_provider.get_logger("core.telemetry")
    add_log_sink(log_level())
