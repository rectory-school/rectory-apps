"""Tests for sending telemetry, against a real local OTLP receiver"""

import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests
from django.conf import settings
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import (
    ExportLogsServiceRequest,
)
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import (
    ExportMetricsServiceRequest,
)
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
)
from opentelemetry.proto.trace.v1.trace_pb2 import Status


class Receiver:
    def __init__(self):
        received = self.received = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                received.append((self.path, dict(self.headers), body))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def _decode(self, path, message_type):
        return [
            message_type.FromString(body)
            for request_path, _, body in self.received
            if request_path == path
        ]

    def spans(self):
        return [
            span
            for message in self._decode("/v1/traces", ExportTraceServiceRequest)
            for resource in message.resource_spans
            for scope in resource.scope_spans
            for span in scope.spans
        ]

    def logs(self):
        return [
            record
            for message in self._decode("/v1/logs", ExportLogsServiceRequest)
            for resource in message.resource_logs
            for scope in resource.scope_logs
            for record in scope.log_records
        ]


@pytest.fixture()
def receiver():
    receiver = Receiver()
    thread = threading.Thread(target=receiver.server.serve_forever)
    thread.start()
    yield receiver
    receiver.server.shutdown()
    receiver.server.server_close()
    thread.join()


def _attributes(item) -> dict:
    return {
        a.key: getattr(a.value, a.value.WhichOneof("value")) for a in item.attributes
    }


def _environment(tmp_path, receiver) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("OTEL_")}

    return {
        **env,
        "LOG_FORMAT": "json",
        "LOG_LEVEL": "DEBUG",
        "DEBUG": "false",
        "ALLOWED_HOSTS": "127.0.0.1",
        "SECURE_SSL_REDIRECT": "false",
        "DATABASE_URL": f"sqlite:///{tmp_path / 'db.sqlite3'}",
        "OTEL_EXPORTER_OTLP_ENDPOINT": receiver.url,
        "OTEL_EXPORTER_OTLP_HEADERS": "Authorization=Bearer%20a-token",
    }


def _free_port() -> int:
    with ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler) as server:
        return server.server_port


def test_failed_job_is_sent_before_exit(tmp_path, receiver):
    # The database has no tables, so the job fails
    result = subprocess.run(
        [sys.executable, "manage.py", "tick"],
        cwd=settings.BASE_DIR,
        env=_environment(tmp_path, receiver),
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 1, result.stdout + result.stderr

    [span] = [s for s in receiver.spans() if s.name == "job.tick"]
    assert span.status.code == Status.STATUS_CODE_ERROR
    assert [e.name for e in span.events] == ["exception"]

    [record] = [r for r in receiver.logs() if r.body.string_value == "Job failed"]
    assert record.trace_id == span.trace_id
    assert record.severity_text == "ERROR"
    assert _attributes(record)["job"] == "tick"
    assert _attributes(record)["exception.type"] == "OperationalError"
    assert f'"trace_id": "{span.trace_id.hex()}"' in result.stdout

    assert {h["authorization"] for _, h, _ in receiver.received} == {"Bearer a-token"}


def test_web_requests(tmp_path, receiver):
    # Pages only render once static files are collected, which shouldn't be done
    # into the working copy
    (tmp_path / "telemetry_settings.py").write_text(
        f"from core.settings import *\nSTATIC_ROOT = {str(tmp_path / 'static')!r}\n"
    )
    env = {
        **_environment(tmp_path, receiver),
        "DJANGO_SETTINGS_MODULE": "telemetry_settings",
        "PYTHONPATH": str(tmp_path),
    }

    for command in (["migrate"], ["collectstatic", "--noinput"]):
        subprocess.run(
            [sys.executable, "manage.py", *command],
            cwd=settings.BASE_DIR,
            env={**env, "OTEL_SDK_DISABLED": "true"},
            check=True,
            capture_output=True,
            timeout=120,
        )

    port = _free_port()
    url = f"http://127.0.0.1:{port}"

    with (tmp_path / "output").open("w") as out:
        server = subprocess.Popen(
            [sys.executable, "-m", "gunicorn", "--bind", f"127.0.0.1:{port}"]
            + ["core.wsgi:application"],
            cwd=settings.BASE_DIR,
            env=env,
            stdout=out,
            stderr=subprocess.STDOUT,
        )

        try:
            deadline = time.monotonic() + 30
            while True:
                try:
                    # A health check comes with a host that isn't allowed
                    health = requests.get(
                        f"{url}/aliveness_check",
                        headers={"Host": "10.0.0.1"},
                        timeout=10,
                    )
                    break
                except requests.ConnectionError:
                    assert time.monotonic() < deadline
                    time.sleep(0.1)

            page = requests.get(f"{url}/accounts/login/?q=a-student", timeout=10)
        finally:
            server.terminate()
            server.wait(timeout=30)

    assert health.status_code == 200
    assert page.status_code == 200

    [request_span] = [
        s
        for s in receiver.spans()
        if _attributes(s).get("url.path") == "/accounts/login/native/"
    ]
    assert _attributes(request_span)["app.cpu_time_ms"] > 0

    [render] = [s for s in receiver.spans() if s.name == "template.render"]
    assert render.parent_span_id == request_span.span_id
    assert _attributes(render)["app.rendered_bytes"] > 0

    metric_names = {
        metric.name
        for _, _, body in filter(lambda r: r[0] == "/v1/metrics", receiver.received)
        for resource in ExportMetricsServiceRequest.FromString(body).resource_metrics
        for scope in resource.scope_metrics
        for metric in scope.metrics
    }
    assert {"process.memory.usage", "process.cpu.time"} <= metric_names

    server_spans = [s for s in receiver.spans() if "url.path" in _attributes(s)]
    assert server_spans
    assert "[redacted]" in {_attributes(s).get("url.query") for s in server_spans}

    handled = [r for r in receiver.logs() if r.body.string_value == "Request handled"]
    assert {r.trace_id for r in handled} == {s.trace_id for s in server_spans}

    sent = b"".join(body for _, _, body in receiver.received)
    assert b"a-student" not in sent
    assert "/aliveness_check" not in {_attributes(s)["url.path"] for s in server_spans}


def test_blackbaud_calls_are_traced(tmp_path, receiver):
    env = {
        **_environment(tmp_path, receiver),
        # The receiver stands in for Blackbaud, and its empty answer fails the sync
        "BLACKBAUD_TOKEN_URL": f"{receiver.url}/token",
        "BLACKBAUD_API_BASE": receiver.url,
        "BLACKBAUD_OAUTH_KEY": "key",
        "BLACKBAUD_OAUTH_SECRET": "secret",
    }
    subprocess.run(
        [sys.executable, "manage.py", "migrate"],
        cwd=settings.BASE_DIR,
        env={**env, "OTEL_SDK_DISABLED": "true"},
        check=True,
        capture_output=True,
        timeout=120,
    )

    subprocess.run(
        [sys.executable, "manage.py", "sis_sync", "--force"],
        cwd=settings.BASE_DIR,
        env=env,
        capture_output=True,
        timeout=60,
    )

    spans = receiver.spans()
    [job] = [s for s in spans if s.name == "job.sis_sync"]
    [call] = [
        s for s in spans if _attributes(s).get("url.full") == f"{receiver.url}/token"
    ]
    assert call.trace_id == job.trace_id
    assert _attributes(call)["code.file.path"].startswith("blackbaud/")
    assert _attributes(call)["code.line.number"] > 0


def test_traced_functions_are_sent(tmp_path, receiver):
    env = _environment(tmp_path, receiver)
    subprocess.run(
        [sys.executable, "manage.py", "migrate"],
        cwd=settings.BASE_DIR,
        env={**env, "OTEL_SDK_DISABLED": "true"},
        check=True,
        capture_output=True,
        timeout=120,
    )

    # Imported before telemetry is set up, as they are under gunicorn
    script = (
        "import django; from core import telemetry; django.setup();"
        "from blackbaud.advising import get_advisees; telemetry.setup();"
        "get_advisees()"
    )
    subprocess.run(
        [sys.executable, "-c", script],
        cwd=settings.BASE_DIR,
        env={**env, "DJANGO_SETTINGS_MODULE": "core.settings"},
        check=True,
        capture_output=True,
        timeout=60,
    )

    names = [s.name for s in receiver.spans()]
    assert names.count("blackbaud.advising.get_advisees") == 1
