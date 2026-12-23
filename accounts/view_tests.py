from urllib.parse import urlencode

import pytest
from django.contrib import auth
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.http.response import HttpResponseRedirect
from django.test.client import Client
from django.urls import reverse

from accounts.models import User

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
        "/blackbaud/",
        "/blackbaud/reports/advisors/",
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


@pytest.mark.django_db
def test_emails_are_unique_in_any_case():
    User.objects.create(email="user@example.org")
    duplicate = User(email="User@Example.org", password="unused")

    with pytest.raises(ValidationError, match="already exists"):
        duplicate.full_clean()

    with pytest.raises(IntegrityError):
        duplicate.save()


@pytest.mark.django_db
def test_native_login_ignores_email_case(client: Client):
    user = User.objects.create_user("user@example.org", "correct horse")

    assert client.login(username="User@Example.org", password="correct horse")
    assert auth.get_user(client) == user


@pytest.mark.django_db
def test_social_login_ignores_email_case(client: Client, monkeypatch, settings):
    """This also covers the bypass for accounts outside the allowed domains"""

    settings.GOOGLE_OAUTH_CLIENT_ID = "client-id"
    monkeypatch.setattr(views, "allowed_domains", ["school.example"])
    # Google signs these tokens, so a real one can't be made here
    monkeypatch.setattr(
        views.id_token,
        "verify_oauth2_token",
        lambda *args: {
            "given_name": "Test",
            "family_name": "User",
            "email": "user@example.org",
        },
    )
    user = User.objects.create(email="User@Example.org", allow_google_hd_bypass=True)

    client.post(reverse("accounts:login"), {"credential": "token"})

    assert auth.get_user(client) == user
    assert User.objects.count() == 1


@pytest.mark.django_db
def test_users_can_be_searched_for_in_the_admin(
    client: Client, superuser, static_files
):
    """Postgres only allows this on a case-insensitive column from version 18"""

    superuser.is_staff = True
    superuser.save()
    User.objects.create(email="Pat.Smith@example.org")
    client.force_login(superuser)

    response = client.get(reverse("admin:accounts_user_changelist"), {"q": "SMITH@"})

    assert [obj.email for obj in response.context["cl"].queryset] == [
        "Pat.Smith@example.org"
    ]


@pytest.mark.django_db
def test_login_page_signs_in_automatically(client: Client, settings, static_files):
    settings.GOOGLE_OAUTH_CLIENT_ID = "client-id"

    content = client.get(reverse("accounts:login")).content.decode()

    assert 'data-auto_prompt="false"' not in content
    # Not back to the login page
    assert 'data-login_uri="http://testserver/accounts/login/?next=/"' in content


@pytest.mark.django_db
def test_rejected_domain_is_explained_and_not_retried(
    client: Client, monkeypatch, settings, static_files
):
    settings.GOOGLE_OAUTH_CLIENT_ID = "client-id"
    monkeypatch.setattr(views, "allowed_domains", ["school.example"])
    # Google signs these tokens, so a real one can't be made here
    monkeypatch.setattr(
        views.id_token,
        "verify_oauth2_token",
        lambda *args: {
            "given_name": "Test",
            "family_name": "User",
            "email": "user@example.org",
        },
    )

    response = client.post(
        reverse("accounts:login"), {"credential": "token"}, follow=True
    )
    content = response.content.decode()

    assert "Login is only allowed from school.example" in content
    assert 'data-auto_prompt="false"' in content


@pytest.mark.django_db
def test_logging_out_stops_automatic_sign_in(
    client: Client, settings, superuser, static_files
):
    settings.GOOGLE_OAUTH_CLIENT_ID = "client-id"
    client.force_login(superuser)
    client.get(reverse("accounts:logout"))

    content = client.get(reverse("accounts:login")).content.decode()

    assert 'data-auto_prompt="false"' in content


@pytest.mark.django_db
def test_google_is_only_loaded_on_the_login_page(
    client: Client, superuser, static_files
):
    client.force_login(superuser)

    content = client.get("/").content.decode()

    assert "accounts.google.com" not in content
