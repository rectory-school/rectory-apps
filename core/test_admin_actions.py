"""Tests that admin actions are only offered to users who can make changes"""

import pytest
from django.contrib import admin
from django.contrib.auth.models import Permission
from django.test import RequestFactory

from accounts.models import User
from enrichment.models import EmailConfig, Option, Slot

ACTIONS = [
    (User, "clear_password"),
    (Slot, "reset_edit_time"),
    (Option, "disable_today"),
    (Option, "remove_end_date"),
    (EmailConfig, "send_now"),
]


@pytest.mark.django_db
@pytest.mark.parametrize("model,action", ACTIONS)
@pytest.mark.parametrize("permission,offered", [("view", False), ("change", True)])
def test_action_requires_change_permission(
    rf: RequestFactory, model, action: str, permission: str, offered: bool
):
    user = User.objects.create(email="staff@example.org")
    user.user_permissions.add(
        Permission.objects.get(
            content_type__app_label=model._meta.app_label,
            codename=f"{permission}_{model._meta.model_name}",
        )
    )

    request = rf.get("/")
    request.user = user

    actions = admin.site.get_model_admin(model).get_actions(request)
    assert (action in actions) == offered
