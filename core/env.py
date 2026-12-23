"""The environment variables that configure the app

Each field is named for its variable. A variable that is empty counts as unset,
and a value that can't be read stops the app from starting.

This doesn't import Django, as gunicorn's master process sets up logging
without it.
"""

from secrets import token_hex
from typing import Annotated

from pydantic import BeforeValidator, Field
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


def _split(value: object) -> object:
    if isinstance(value, str):
        return [item for item in value.split(",") if item]

    return value


# Written as a,b,c, rather than the JSON that pydantic-settings expects
CommaList = Annotated[list[str], NoDecode, BeforeValidator(_split)]


class LoggingEnvironment(BaseSettings):
    """What logging needs. See core/logging.py."""

    model_config = SettingsConfigDict(
        case_sensitive=True,
        env_ignore_empty=True,
        # A startup error would otherwise print the value, which may be a secret
        hide_input_in_errors=True,
    )

    DEBUG: bool = False
    HOSTED_ENVIRONMENT: bool = False
    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: str | None = None


class Environment(LoggingEnvironment):
    """What the Django settings need"""

    SECRET_KEY: str = Field(default_factory=lambda: token_hex(64))
    # SQLite in the project directory, when unset
    DATABASE_URL: str | None = None

    ALLOWED_HOSTS: CommaList = ["127.0.0.1", "localhost"]
    CSRF_TRUSTED_ORIGINS: CommaList = [
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]
    CSRF_COOKIE_SECURE: bool = False
    SECURE_SSL_REDIRECT: bool = False
    SESSION_COOKIE_SECURE: bool = False
    SECURE_HSTS_SECONDS: int | None = None

    GOOGLE_OAUTH_CLIENT_ID: str | None = None
    GOOGLE_HOSTED_DOMAINS: CommaList = []

    EMAIL_BASE_URL: str = "http://localhost:8000"
    STORED_MAIL_SEND_ENABLED: bool = True
    EMAIL_BACKEND: str = "django.core.mail.backends.filebased.EmailBackend"
    MAILGUN_API_KEY: str | None = None
    MAILGUN_SENDER_DOMAIN: str | None = None
    SERVER_EMAIL: str = "root@localhost"
    DEFAULT_FROM_EMAIL: str = "root@localhost"
    DJANGO_ADMINS: CommaList = []
    DJANGO_MANAGERS: CommaList = []

    BLACKBAUD_TOKEN_URL: str | None = None
    BLACKBAUD_API_BASE: str | None = None
    BLACKBAUD_OAUTH_KEY: str | None = None
    BLACKBAUD_OAUTH_SECRET: str | None = None
    BLACKBAUD_TIMEOUT: float = 30
    BLACKBAUD_ALLOW_MASS_DEACTIVATION: bool = False

    DEFAULT_FILE_STORAGE: str = "django.core.files.storage.FileSystemStorage"
    MEDIA_URL: str = "/media/"
