"""Tests for the nav template tags"""

import pytest
from django.contrib.auth.models import Permission
from django.template import Context
from django.test import RequestFactory

from accounts.models import User
from nav.templatetags.nav_tags import _nav_item, auth_button


def test_nav_item():
    assert _nav_item("Admin", "/admin/", ["active"], hover="Hover") == (
        '<li class="nav-item active" title="Hover">'
        '<a class="nav-link" href="/admin/">Admin</a></li>'
    )


def test_nav_item_escapes_values():
    actual = _nav_item("<b>title</b>", '/"><b>url</b>', hover='"><b>hover</b>')

    assert "<b>" not in actual
    assert "&lt;b&gt;title&lt;/b&gt;" in actual


@pytest.mark.parametrize("is_hijacked", [False, True])
def test_auth_button_escapes_user_name(rf: RequestFactory, is_hijacked: bool):
    user = User(pk=1, email="user@example.org", first_name="<b>A</b>", last_name="B")
    user.is_hijacked = is_hijacked  # type: ignore[attr-defined]
    request = rf.get("/")
    request.user = user

    actual = auth_button(Context({"request": request}))

    assert "<b>" not in actual
    assert "&lt;b&gt;A&lt;/b&gt; B" in actual


@pytest.mark.django_db
@pytest.mark.parametrize(
    "codename,shown",
    [
        ("assign_all_advisees", True),
        ("assign_other_advisees", True),
        ("view_reports", True),
        # Doesn't give access to any of the pages
        ("set_admin_locked", False),
    ],
)
def test_enrichment_link_is_shown_to_those_who_can_use_it(
    client, static_files, codename: str, shown: bool
):
    user = User.objects.create(email="user@example.org")
    user.user_permissions.add(
        Permission.objects.get(content_type__app_label="enrichment", codename=codename)
    )
    client.force_login(user)

    content = client.get("/").content.decode()

    assert ('href="/enrichment/"' in content) == shown
