"""Project-wide middleware"""

import time
from uuid import uuid4

from django.urls import Resolver404, resolve
from loguru import logger

# Views with a secret in the URL path, which is left out of the access log.
# Add the view name of any new one here.
SECRET_PATH_VIEWS = {
    # Anyone with the emailed code can log in
    "accounts:login-email",
}


def _view_name(request) -> str | None:
    if request.resolver_match:
        return request.resolver_match.view_name

    # A link that has lost its trailing slash matches nothing, and gets redirected
    # with its secret still in the path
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

        with logger.contextualize(**context):
            start = time.monotonic()
            response = self.get_response(request)
            duration = time.monotonic() - start

            view = _view_name(request)

            logger.bind(
                method=request.method,
                path="[redacted]" if view in SECRET_PATH_VIEWS else request.path,
                view=view,
                status=response.status_code,
                duration_ms=round(duration * 1000, 1),
            ).info("Request handled")

            return response
