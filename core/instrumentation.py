"""Instrumentation of our own, for what the OpenTelemetry libraries leave out

Without these, time spent in Python shows up in a trace only as a gap between
queries. core.telemetry turns them on.
"""

import os
import sys
import time
from functools import wraps
from types import FrameType

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.template.response import SimpleTemplateResponse
from opentelemetry import context, trace
from opentelemetry.sdk.trace import Span, SpanProcessor

tracer = trace.get_tracer(__name__)

# Entry points and wrappers, which are on the stack without being what made a call
_SKIPPED_FILES = {
    "manage.py",
    "core/instrumentation.py",
    "core/management/base.py",
    "core/tracing.py",
}


def start_cpu_timer(request: HttpRequest) -> None:
    # setattr, as this isn't an attribute HttpRequest is declared with
    setattr(request, "_cpu_started", time.thread_time())


def record_cpu_time(
    span: trace.Span, request: HttpRequest, response: HttpResponse
) -> None:
    """How long the request kept a CPU busy, to tell working apart from waiting

    A request is handled on a single thread, so that thread's CPU time is its own.
    """

    if (started := getattr(request, "_cpu_started", None)) is not None:
        span.set_attribute(
            "app.cpu_time_ms", round((time.thread_time() - started) * 1000, 1)
        )


def _calling_code() -> dict[str, str | int]:
    """The innermost frame on the stack that is in our own code"""

    # Plain string handling, as this runs for every query
    prefix = f"{settings.BASE_DIR}{os.sep}"
    frame: FrameType | None = sys._getframe()

    while frame:
        filename = frame.f_code.co_filename

        # The virtualenv is inside the project directory when deployed
        if filename.startswith(prefix) and "site-packages" not in filename:
            relative = filename.removeprefix(prefix).replace(os.sep, "/")
            # Middleware is on the stack for everything that happens in a request
            passing_through = (
                relative.endswith("/middleware.py")
                and frame.f_code.co_name == "__call__"
            )

            if relative not in _SKIPPED_FILES and not passing_through:
                return {
                    "code.file.path": relative,
                    "code.line.number": frame.f_lineno,
                    "code.function.name": frame.f_code.co_qualname,
                }

        frame = frame.f_back

    return {}


class CallingCodeProcessor(SpanProcessor):
    """Records where in our code each query and outgoing request was made

    Queries that Django or a template makes on its own have nothing to record.
    """

    def on_start(
        self, span: Span, parent_context: context.Context | None = None
    ) -> None:
        if span.kind == trace.SpanKind.CLIENT:
            span.set_attributes(_calling_code())


def instrument_template_responses() -> None:
    """Give template rendering a span of its own

    This covers class-based views and the admin, but not render() and
    render_to_string(). The template engine isn't wrapped instead, as every form
    widget is rendered through it.
    """

    render = SimpleTemplateResponse.render

    @wraps(render)
    def traced_render(response: SimpleTemplateResponse) -> SimpleTemplateResponse:
        if response.is_rendered:
            return render(response)

        with tracer.start_as_current_span("template.render") as span:
            name = response.template_name

            if isinstance(name, str):
                span.set_attribute("app.template", name)
            elif isinstance(name, list | tuple):
                span.set_attribute("app.template", [str(item) for item in name])

            rendered = render(response)
            span.set_attribute("app.rendered_bytes", len(rendered.content))

            return rendered

    # setattr, as mypy doesn't allow assigning to a method
    setattr(SimpleTemplateResponse, "render", traced_render)
