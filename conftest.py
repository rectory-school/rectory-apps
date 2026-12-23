import shutil
import tempfile
import uuid
from contextlib import contextmanager

import pytest
from django.core.management import call_command
from django.test import override_settings

from accounts.models import User

pytest_plugins = ["core.pytest_step_summary"]


@pytest.fixture(autouse=True)
def native_login(settings, monkeypatch):
    """Ignore any Google client ID in the environment, which changes the login page"""

    # For the tests that start another process
    monkeypatch.delenv("GOOGLE_OAUTH_CLIENT_ID", raising=False)
    settings.GOOGLE_OAUTH_CLIENT_ID = None


@pytest.fixture(autouse=True)
def no_telemetry(monkeypatch):
    """Keep tests from sending telemetry to wherever the environment points"""

    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)


@contextmanager
def static_files_context():
    static_root = tempfile.mkdtemp(prefix="test_static")
    with override_settings(STATIC_ROOT=static_root):
        try:
            call_command("collectstatic", "--noinput")
            yield
        finally:
            shutil.rmtree(static_root)


@pytest.fixture()
def superuser() -> User:
    user = User()
    user.email = f"{uuid.uuid4().hex}@example.org"
    user.is_staff = True
    user.is_superuser = True
    user.save()

    return user


@pytest.fixture()
def static_files():
    with static_files_context():
        yield
