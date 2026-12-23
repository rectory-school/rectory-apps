from urllib.parse import urlencode

import pytest
from django.contrib import auth
from django.http.response import HttpResponseRedirect
from django.test.client import Client
from django.urls import reverse

from . import views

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


@pytest.mark.django_db
@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/accounts/login/",
        "/accounts/login/native/",
        "/accounts/logout/",
        "/accounts/reset-session/",
        "/admin/",
        "/admin/login/",
        "/enrichment/",
        "/nope",
    ],
)
def test_public_urls_do_not_query(
    client: Client, settings, static_files, django_assert_num_queries, path: str
):
    """An anonymous visitor shouldn't wake a sleeping database"""

    settings.GOOGLE_OAUTH_CLIENT_ID = "client-id"

    with django_assert_num_queries(0):
        client.get(path)


@pytest.mark.django_db
def test_logout(client: Client, superuser):
    client.force_login(superuser)

    client.get(reverse("accounts:logout"))

    assert not auth.get_user(client).is_authenticated
    assert client.session[views.USER_DID_LOGOUT_KEY]
