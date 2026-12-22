import pytest
from django.core.management import call_command

from blackbaud.models import SyncConfig


@pytest.mark.django_db
def test_disabled_sync_does_nothing(settings, capsys):
    # Trying to sync without these would raise
    settings.BLACKBAUD_TOKEN_URL = None
    settings.BLACKBAUD_API_BASE = None
    config = SyncConfig.get_solo()
    config.sync_enabled = False
    config.save()

    call_command("sis_sync")

    config.refresh_from_db()
    assert config.last_sync_attempt is None
    assert "not currently enabled" in capsys.readouterr().out
