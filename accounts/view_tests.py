from datetime import timedelta
from urllib.parse import urlencode

import pytest
from django.contrib import auth
from django.core import mail
from django.http.response import HttpResponseRedirect
from django.test.client import Client
from django.urls import reverse
from django.utils import timezone

from . import models, views


@pytest.mark.django_db
def test_email_login_send_code(client: Client):
    """Test that the code is sent for an email login"""

    user = models.User()
    user.email = "user@example.org"
    user.save()

    cfg = models.LoginConfiguration.get_solo()
    cfg.enable_email_login = True
    cfg.save()

    url = reverse("accounts:login-email")
    form_data = {"email_address": user.email}
    resp = client.post(url, form_data)
    assert isinstance(resp, HttpResponseRedirect)

    code = models.TemporaryLoginCode.objects.filter(user=user).get().code
    assert code

    assert len(mail.outbox) == 1
    msg = mail.outbox[0]

    # Sanity check to ensure the generated code is somewhere in the outgoing email
    assert code in msg.body


@pytest.mark.django_db
def test_email_login_with_code(client: Client):
    """Ensure a user can log in with a code"""

    user = models.User()
    user.email = "user@example.org"
    user.save()

    cfg = models.LoginConfiguration.get_solo()
    cfg.enable_email_login = True
    cfg.save()

    code_obj = models.TemporaryLoginCode()
    code_obj.user = user
    code_obj.expiration = timezone.now() + timedelta(minutes=30)
    code_obj.save()

    url = reverse("accounts:login-email", kwargs={"code": code_obj.code})
    resp = client.get(url)
    assert isinstance(resp, HttpResponseRedirect)

    logged_in_user = auth.get_user(client)
    assert logged_in_user == user


@pytest.mark.django_db
def test_request_code_disabled(client: Client):
    """When email codes are disabled, ensure they can't be sent"""

    cfg = models.LoginConfiguration.get_solo()
    cfg.enable_email_login = False
    cfg.save()

    url = reverse("accounts:login-email")
    landing_url = reverse("accounts:login")

    resp = client.get(url)
    assert isinstance(resp, HttpResponseRedirect)
    assert resp.url == landing_url


NEXT_URLS = [
    ("/enrichment/?a=1", "/enrichment/?a=1"),
    ("http://testserver/enrichment/", "http://testserver/enrichment/"),
    ("https://other.example/", "/"),
    ("//other.example/", "/"),
    ("javascript:alert(1)", "/"),
    ("", "/"),
    (None, "/"),
]


def _with_next(url: str, next_url: str | None) -> str:
    if next_url is None:
        return url

    return f"{url}?{urlencode({'next': next_url})}"


@pytest.mark.django_db
@pytest.mark.parametrize("next_url,expected", NEXT_URLS)
@pytest.mark.parametrize("url_name", ["accounts:logout", "accounts:reset-session"])
def test_logout_next_url(
    client: Client, url_name: str, next_url: str | None, expected: str
):
    resp = client.get(_with_next(reverse(url_name), next_url))
    assert isinstance(resp, HttpResponseRedirect)
    assert resp.url == expected


@pytest.mark.django_db
@pytest.mark.parametrize("next_url,expected", NEXT_URLS)
def test_code_login_next_url(client: Client, next_url: str | None, expected: str):
    cfg = models.LoginConfiguration.get_solo()
    cfg.enable_email_login = True
    cfg.save()

    code_obj = models.TemporaryLoginCode.objects.create(
        user=models.User.objects.create(email="user@example.org"),
        expiration=timezone.now() + timedelta(minutes=30),
    )

    url = reverse("accounts:login-email", kwargs={"code": code_obj.code})
    resp = client.get(_with_next(url, next_url))
    assert isinstance(resp, HttpResponseRedirect)
    assert resp.url == expected


@pytest.mark.django_db
@pytest.mark.parametrize("next_url,expected", NEXT_URLS)
def test_social_login_next_url(
    client: Client, monkeypatch, settings, next_url: str | None, expected: str
):
    settings.GOOGLE_OAUTH_CLIENT_ID = "client-id"
    monkeypatch.setattr(views, "allowed_domains", [])
    monkeypatch.setattr(
        views.id_token,
        "verify_oauth2_token",
        lambda *args: {
            "given_name": "Test",
            "family_name": "User",
            "email": "user@example.org",
        },
    )

    url = _with_next(reverse("accounts:login"), next_url)
    resp = client.post(url, {"credential": "token"})
    assert isinstance(resp, HttpResponseRedirect)
    assert resp.url == expected
