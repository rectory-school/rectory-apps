import os

# Imported at runtime, as gunicorn evaluates the hooks' annotations
from gunicorn.arbiter import Arbiter
from gunicorn.workers.base import Worker

wsgi_app = "core.wsgi:application"
bind = ":8000"

workers = int(os.environ.get("GUNICORN_WORKERS", "1"))
# More than one thread switches gunicorn to its threaded worker
threads = int(os.environ.get("GUNICORN_THREADS", "1"))

# Keeps worker heartbeats in memory in the container. macOS has no /dev/shm.
if os.path.isdir("/dev/shm"):
    worker_tmp_dir = "/dev/shm"

logger_class = "core.logging.GunicornLogger"


def post_fork(server: Arbiter, worker: Worker) -> None:
    # Imported here, after gunicorn has put the app on the path
    from core import telemetry

    telemetry.setup()
