import os
import subprocess
import sys

import pytest
from django.conf import settings


def _config(env: dict[str, str]) -> dict[str, str]:
    """The settings gunicorn would start with, given these environment variables"""

    base = {k: v for k, v in os.environ.items() if not k.startswith("GUNICORN_")}
    base.pop("WEB_CONCURRENCY", None)

    result = subprocess.run(
        # gunicorn.conf.py is picked up from the working directory
        [sys.executable, "-m", "gunicorn", "--print-config"],
        cwd=settings.BASE_DIR,
        env=base | env,
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    lines = (line.partition("=") for line in result.stdout.splitlines())
    return {key.strip(): value.strip() for key, _, value in lines}


@pytest.mark.parametrize(
    "env, workers, threads",
    [
        ({}, "1", "1"),
        ({"GUNICORN_WORKERS": "3"}, "3", "1"),
        ({"GUNICORN_THREADS": "4"}, "1", "4"),
    ],
)
def test_workers_and_threads(env, workers, threads):
    config = _config(env)

    assert config["workers"] == workers
    assert config["threads"] == threads
