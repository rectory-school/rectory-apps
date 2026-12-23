"""Tests for reading the environment"""

import json
import os
import subprocess
import sys

import pytest
from django.conf import settings
from pydantic import ValidationError

from core.env import Environment


@pytest.fixture()
def environment(monkeypatch):
    """Read the settings from only the given environment variables"""

    for name in Environment.model_fields:
        monkeypatch.delenv(name, raising=False)

    def apply(**env):
        for name, value in env.items():
            monkeypatch.setenv(name, value)

        return Environment()

    return apply


def test_comma_separated_lists(environment):
    env = environment(ALLOWED_HOSTS="a.example.org,b.example.org,")

    assert env.ALLOWED_HOSTS == ["a.example.org", "b.example.org"]


def test_empty_variables_count_as_unset(environment):
    env = environment(
        ALLOWED_HOSTS="",
        GOOGLE_HOSTED_DOMAINS="",
        GOOGLE_OAUTH_CLIENT_ID="",
        STORED_MAIL_SEND_ENABLED="",
    )

    assert env.ALLOWED_HOSTS == ["127.0.0.1", "localhost"]
    assert env.GOOGLE_HOSTED_DOMAINS == []
    assert env.GOOGLE_OAUTH_CLIENT_ID is None
    assert env.STORED_MAIL_SEND_ENABLED is True


@pytest.mark.parametrize("value", ["TRUE", "true", "1", "yes", "on"])
def test_true_values(environment, value):
    assert environment(SECURE_SSL_REDIRECT=value).SECURE_SSL_REDIRECT is True


def test_mistyped_boolean_is_rejected_without_printing_it(environment):
    with pytest.raises(ValidationError, match="SECURE_SSL_REDIRECT") as error:
        environment(SECURE_SSL_REDIRECT="ture")

    assert "ture" not in str(error.value)


def test_django_gets_the_parsed_values(environment):
    environment(
        DATABASE_URL="postgres://user:p%40ss@db.example.org:25060/app?sslmode=require",
        DJANGO_ADMINS="Admin <admin@example.org>",
    )
    script = (
        "import json; from django.conf import settings as s; "
        "print(json.dumps([s.DATABASES['default'], s.ADMINS]))"
    )

    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=settings.BASE_DIR,
        env={**os.environ, "DJANGO_SETTINGS_MODULE": "core.settings"},
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert result.returncode == 0, result.stderr
    database, admins = json.loads(result.stdout)
    assert database["ENGINE"] == "django.db.backends.postgresql"
    assert database["NAME"] == "app"
    assert database["USER"] == "user"
    assert database["PASSWORD"] == "p@ss"
    assert database["HOST"] == "db.example.org"
    assert database["PORT"] == 25060
    assert database["OPTIONS"] == {"sslmode": "require"}
    assert admins == [["Admin", "admin@example.org"]]
