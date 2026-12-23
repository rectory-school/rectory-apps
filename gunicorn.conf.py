logger_class = "core.logging.GunicornLogger"


def post_fork(server, worker):
    # Imported here, after gunicorn has put the app on the path
    from core import telemetry

    telemetry.setup()
