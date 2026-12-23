"""Project-wide middleware"""

import time
from uuid import uuid4

from django.urls import Resolver404, resolve
from loguru import logger
from opentelemetry import trace

from core import telemetry


def _view_name(request) -> str | None:
    if request.resolver_match:
        return request.resolver_match.view_name

    try:
        return resolve(f"{request.path_info}/").view_name
    except Resolver404:
        return None


class LogContextMiddleware:
    """Logs each request, and tags every line written during it with who made it

    This has to come after the authentication and session middleware.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        context = {"request_id": uuid4().hex}

        if request.user.is_authenticated:
            context["user_id"] = request.user.pk

        # The first entry is who logged in, before any hijacking
        if history := request.session.get("hijack_history"):
            context["real_user_id"] = history[0]

        span = trace.get_current_span()
        for key, value in context.items():
            span.set_attribute("user.id" if key == "user_id" else f"app.{key}", value)

        with logger.contextualize(**context):
            start = time.monotonic()
            response = self.get_response(request)
            duration = time.monotonic() - start

            view = _view_name(request)

            logger.bind(
                method=request.method,
                path=(
                    telemetry.REDACTED
                    if telemetry.has_secret_path(request)
                    else request.path
                ),
                view=view,
                status=response.status_code,
                duration_ms=round(duration * 1000, 1),
            ).info("Request handled")

            return response
