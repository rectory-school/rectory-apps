"""Tests for running the sync from the command line"""

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests
from django.core.management import call_command

from blackbaud.models import SyncConfig


def _use_blackbaud(settings, port: int):
    url = f"http://127.0.0.1:{port}"
    settings.BLACKBAUD_TOKEN_URL = url
    settings.BLACKBAUD_API_BASE = url
    settings.BLACKBAUD_OAUTH_KEY = "key"
    settings.BLACKBAUD_OAUTH_SECRET = "secret"


@pytest.fixture()
def stalled_blackbaud(settings):
    """A Blackbaud server that accepts connections and never answers"""

    with socket.create_server(("127.0.0.1", 0)) as server:
        _use_blackbaud(settings, server.getsockname()[1])
        settings.BLACKBAUD_TIMEOUT = 0.1
        yield


class EmptySchool(BaseHTTPRequestHandler):
    """Answers like Blackbaud would for a school with no records"""

    def do_POST(self):
        # Closing with the body unread can reset the connection
        self.rfile.read(int(self.headers["Content-Length"]))
        self._respond({"access_token": "token", "expires_in": 3600})

    def do_GET(self):
        self._respond({"records": []})

    def _respond(self, data: dict):
        self.send_response(200)
        self.send_header("x-total-count", "0")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def log_message(self, *args):
        pass


@pytest.fixture()
def empty_blackbaud(settings):
    with ThreadingHTTPServer(("127.0.0.1", 0), EmptySchool) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        _use_blackbaud(settings, server.server_port)

        try:
            yield
        finally:
            server.shutdown()
            thread.join()


def _set_enabled(enabled: bool):
    config = SyncConfig.get_solo()
    config.sync_enabled = enabled
    config.save()


@pytest.mark.django_db
def test_successful_sync_records_the_time(empty_blackbaud):
    call_command("sis_sync")

    assert SyncConfig.get_solo().last_sync_time is not None


@pytest.mark.django_db
def test_disabled_sync_does_nothing(stalled_blackbaud, capsys):
    _set_enabled(False)

    call_command("sis_sync")

    assert SyncConfig.get_solo().last_sync_time is None
    assert "not currently enabled" in capsys.readouterr().out


@pytest.mark.django_db
@pytest.mark.parametrize("enabled,args", [(True, []), (False, ["--force"])])
def test_stalled_request_times_out(stalled_blackbaud, enabled: bool, args: list[str]):
    _set_enabled(enabled)

    with pytest.raises(requests.Timeout):
        call_command("sis_sync", *args)

    assert SyncConfig.get_solo().last_sync_time is None
