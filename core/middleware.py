"""Project-wide middleware"""

from uuid import uuid4

from loguru import logger


class LogContextMiddleware:
    """Tags every log line written during a request with who made it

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
            return self.get_response(request)
