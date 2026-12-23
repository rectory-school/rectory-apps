"""Tests for running the sync from the command line"""

import socket

import pytest
import requests
from django.core.management import call_command

from blackbaud.models import SyncConfig


@pytest.fixture()
def stalled_blackbaud(settings):
    """A Blackbaud server that accepts connections and never answers"""

    with socket.create_server(("127.0.0.1", 0)) as server:
        url = f"http://127.0.0.1:{server.getsockname()[1]}"
        settings.BLACKBAUD_TOKEN_URL = url
        settings.BLACKBAUD_API_BASE = url
        settings.BLACKBAUD_OAUTH_KEY = "key"
        settings.BLACKBAUD_OAUTH_SECRET = "secret"
        settings.BLACKBAUD_TIMEOUT = 0.1
        yield


def _set_enabled(enabled: bool):
    config = SyncConfig.get_solo()
    config.sync_enabled = enabled
    config.save()


@pytest.mark.django_db
def test_disabled_sync_does_nothing(stalled_blackbaud, capsys):
    _set_enabled(False)

    call_command("sis_sync")

    assert SyncConfig.get_solo().last_sync_attempt is None
    assert "not currently enabled" in capsys.readouterr().out


@pytest.mark.django_db
@pytest.mark.parametrize("enabled,args", [(True, []), (False, ["--force"])])
def test_stalled_request_times_out(stalled_blackbaud, enabled: bool, args: list[str]):
    _set_enabled(enabled)

    with pytest.raises(requests.Timeout):
        call_command("sis_sync", *args)
