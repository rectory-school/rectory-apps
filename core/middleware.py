"""Project-wide middleware"""

import re
import time
from uuid import uuid4

from loguru import logger

# The emailed login link carries its code in the path, and anyone reading the
# logs could use it to log in
LOGIN_CODE = re.compile(r"(/accounts/login/email/)[^/]+")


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

            match = request.resolver_match

            logger.bind(
                method=request.method,
                path=LOGIN_CODE.sub(r"\1[redacted]", request.path),
                view=match.view_name if match else None,
                status=response.status_code,
                duration_ms=round(duration * 1000, 1),
            ).info("Request handled")

            return response
