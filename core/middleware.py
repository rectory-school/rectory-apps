"""Project-wide middleware"""

import time
from collections.abc import Callable
from typing import Any
from uuid import uuid4

from django.http import HttpRequest, HttpResponse
from django.urls import Resolver404, resolve
from loguru import logger
from opentelemetry import trace


def _view_name(request: HttpRequest) -> str | None:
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

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]):
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        context: dict[str, Any] = {"request_id": uuid4().hex}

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
                path=request.path,
                view=view,
                status=response.status_code,
                duration_ms=round(duration * 1000, 1),
            ).info("Request handled")

            return response
