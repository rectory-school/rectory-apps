"""Tests for the logging setup"""

import json
import logging
import os
import re
import subprocess
import sys
import time

import pytest
import requests
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.db import SessionStore
from django.http import HttpResponse
from django.test import RequestFactory
from django.urls import reverse
from loguru import logger

from core.logging import InterceptHandler, configure_logging
from core.middleware import LogContextMiddleware


@pytest.fixture()
def configure(monkeypatch):
    """Reconfigure logging with the given environment variables"""

    def apply(**env):
        for name in ["DEBUG", "HOSTED_ENVIRONMENT", "LOG_FORMAT", "LOG_LEVEL"]:
            monkeypatch.delenv(name, raising=False)
        for name, value in env.items():
            monkeypatch.setenv(name, value)

        configure_logging()

    yield apply

    monkeypatch.undo()
    configure_logging()


def _records(output: str) -> list[dict]:
    """Parse the output, which fails if any line isn't a JSON object"""

    return [json.loads(line)["record"] for line in output.splitlines()]


def test_bound_fields_are_json_keys(configure, capsys):
    configure()

    logger.bind(message_id=5).info("Message sent")

    [record] = _records(capsys.readouterr().out)
    assert record["message"] == "Message sent"
    assert record["extra"] == {"message_id": 5}
    assert record["function"] == "test_bound_fields_are_json_keys"


def test_standard_library_logs_are_json(configure, capsys):
    configure()

    logging.getLogger("django.request").warning("Not found: %s {braces}", "/x")

    [record] = _records(capsys.readouterr().out)
    assert record["message"] == "Not found: /x {braces}"
    assert record["name"] == "django.request"
    assert record["function"] == "test_standard_library_logs_are_json"


def test_console_output_in_development(configure, capsys):
    configure(DEBUG="true")

    logger.bind(message_id=5).info("Message sent")

    out = capsys.readouterr().out
    assert "Message sent {'message_id': 5}" in out
    assert not out.startswith("{")


def test_log_level(configure, capsys):
    configure(LOG_LEVEL="warning")

    logger.info("quiet")
    logger.warning("loud")

    assert [r["message"] for r in _records(capsys.readouterr().out)] == ["loud"]


@pytest.mark.parametrize("level", ["trace", "SUCCESS", "WARN", "FATAL"])
def test_app_starts_with_either_librarys_level_names(tmp_path, level):
    result = subprocess.run(
        [sys.executable, "manage.py", "check"],
        cwd=settings.BASE_DIR,
        env={**_environment(tmp_path), "LOG_LEVEL": level},
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 0, result.stdout + result.stderr


def test_unknown_level(configure):
    with pytest.raises(ValueError, match="LOG_LEVEL"):
        configure(LOG_LEVEL="loud")


def test_bad_log_call_is_reported_not_raised(configure, capsys):
    configure()
    # Handled directly, as pytest's own log handler raises on a bad record
    record = logging.LogRecord(
        "library", logging.WARNING, __file__, 1, "retry %d", ("abc",), None
    )

    InterceptHandler().handle(record)

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "--- Logging error ---" in captured.err


def test_unknown_format(configure):
    with pytest.raises(ValueError, match="LOG_FORMAT"):
        configure(LOG_FORMAT="xml")


@pytest.mark.parametrize(
    "env",
    [{}, {"DEBUG": "true", "HOSTED_ENVIRONMENT": "true", "LOG_FORMAT": "json"}],
)
def test_tracebacks_hide_variables_outside_local_development(configure, capsys, env):
    configure(**env)
    value = "-".join(["student", "secret"])

    try:
        int(value)
    except ValueError:
        # The exception message includes the value, so only log the traceback
        logger.opt(exception=True).error("failed")

    [line] = capsys.readouterr().out.splitlines()
    text = json.loads(line)["text"]
    assert "int(value)" in text
    assert "└" not in text


def test_server_errors_are_emailed_to_admins(settings, mailoutbox):
    settings.ADMINS = [("Admin", "admin@example.org")]

    logging.getLogger("django.request").error("Internal Server Error: /x")

    assert [msg.to for msg in mailoutbox] == [["admin@example.org"]]


@pytest.mark.django_db
def test_request_context(configure, capsys, superuser):
    configure()

    def view(request):
        logger.info("in view")
        return HttpResponse()

    request = RequestFactory().get("/")
    request.user = superuser
    request.session = SessionStore()
    request.session["hijack_history"] = ["42"]

    LogContextMiddleware(view)(request)
    request.user = AnonymousUser()
    request.session = SessionStore()
    LogContextMiddleware(view)(request)

    first, second = [
        r["extra"]
        for r in _records(capsys.readouterr().out)
        if r["message"] == "in view"
    ]
    assert first["user_id"] == superuser.pk
    assert first["real_user_id"] == "42"
    assert set(second) == {"request_id"}
    assert first["request_id"] != second["request_id"]


def _access_records(output: str) -> list[dict]:
    return [r["extra"] for r in _records(output) if r["message"] == "Request handled"]


@pytest.mark.django_db
def test_access_log(configure, capsys, client, superuser):
    client.force_login(superuser)
    configure()

    client.get("/accounts/login/?next=/private")

    [extra] = _access_records(capsys.readouterr().out)
    assert extra["user_id"] == superuser.pk
    assert extra["method"] == "GET"
    assert extra["path"] == "/accounts/login/"
    assert extra["view"] == "accounts:login"
    assert extra["status"] == 302
    assert extra["duration_ms"] >= 0


@pytest.mark.django_db
@pytest.mark.parametrize("trailing_slash", [True, False])
def test_access_log_hides_login_codes(configure, capsys, client, trailing_slash):
    configure()
    path = reverse("accounts:login-email", kwargs={"code": "sensitive-code"})

    client.get(path if trailing_slash else path.rstrip("/"))

    [extra] = _access_records(capsys.readouterr().out)
    assert extra["path"] == "[redacted]"
    assert extra["view"] == "accounts:login-email"


def _environment(tmp_path) -> dict[str, str]:
    return {
        **os.environ,
        "LOG_FORMAT": "json",
        "LOG_LEVEL": "INFO",
        "DEBUG": "false",
        # An empty database, without any tables
        "DATABASE_URL": f"sqlite:///{tmp_path / 'empty.sqlite3'}",
    }


def test_failed_job_logs_only_json(tmp_path):
    result = subprocess.run(
        [sys.executable, "manage.py", "tick"],
        cwd=settings.BASE_DIR,
        env=_environment(tmp_path),
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 1
    assert result.stderr == ""
    record = _records(result.stdout)[-1]
    assert record["message"] == "Job failed"
    assert record["extra"] == {"job": "tick"}
    assert record["exception"]["type"] == "OperationalError"


def test_gunicorn_logs_only_json(tmp_path):
    output = tmp_path / "output"

    with output.open("w") as out:
        server = subprocess.Popen(
            # gunicorn.conf.py is picked up from the working directory
            [sys.executable, "-m", "gunicorn", "--bind", "127.0.0.1:0"]
            + ["core.wsgi:application"],
            cwd=settings.BASE_DIR,
            env=_environment(tmp_path),
            stdout=out,
            stderr=subprocess.STDOUT,
        )

        try:
            deadline = time.monotonic() + 30
            while not (
                url := re.search(r"Listening at: ([^\s\"]+)", output.read_text())
            ):
                assert time.monotonic() < deadline, output.read_text()
                time.sleep(0.1)

            # Only a worker that has finished starting answers. Stopping one any
            # sooner can lose the signal, and gunicorn then waits out its timeout.
            requests.get(f"{url[1]}/aliveness_check", timeout=30)
        finally:
            server.terminate()
            server.wait(timeout=30)

    names = {record["name"] for record in _records(output.read_text())}
    assert "gunicorn.error" in names
