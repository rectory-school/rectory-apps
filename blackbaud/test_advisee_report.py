"""Tests for the advisee report in the admin"""

import pytest
from django.contrib.auth.models import Permission
from django.urls import reverse

from accounts.models import User

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("static_files")]


@pytest.mark.parametrize(
    "is_staff,codenames,status",
    [
        (True, ["view_advisor_list_report"], 200),
        (True, [], 403),
        # Sent to the admin login
        (False, ["view_advisor_list_report"], 302),
    ],
)
def test_access(client, is_staff: bool, codenames: list[str], status: int):
    user = User.objects.create(email="user@example.org", is_staff=is_staff)
    user.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="blackbaud", codename__in=codenames
        )
    )
    client.force_login(user)

    response = client.get(reverse("admin:blackbaud_advisee_report"))

    assert response.status_code == status


@pytest.mark.parametrize("model", ["advisorycourse", "advisoryschool"])
def test_linked_from_advisory_settings(client, superuser, model: str):
    client.force_login(superuser)

    content = client.get(
        reverse(f"admin:blackbaud_{model}_changelist")
    ).content.decode()

    assert f'href="{reverse("admin:blackbaud_advisee_report")}"' in content
