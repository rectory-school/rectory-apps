"""Tests for assigning many students and slots at once"""

from datetime import timedelta

import pytest
from django.contrib.auth.models import Permission
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from enrichment.models import Option, Signup
from enrichment.test_signups import data  # noqa: F401

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("static_files")]

URL = reverse("enrichment:assign-bulk")


def _user(*perms: str) -> User:
    user = User.objects.create(email="manager@example.org")
    user.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="enrichment", codename__in=perms
        )
    )
    return user


@pytest.fixture()
def manager(client) -> User:
    user = _user("assign_all_advisees", "set_admin_locked")
    client.force_login(user)
    return user


@pytest.fixture()
def other(data) -> Option:  # noqa: F811
    return Option.objects.create(
        teacher=data.option.teacher,
        location="Gym",
        start_date=data.option.start_date,
    )


def _form(data, **changes) -> dict:  # noqa: F811
    return {
        "option": data.option.pk,
        "students": [data.student.pk],
        "start_date": data.first_slot.date.isoformat(),
        "end_date": data.second_slot.date.isoformat(),
        "weekdays": [
            data.first_slot.date.weekday(),
            data.second_slot.date.weekday(),
        ],
        "replace": "on",
        **changes,
    }


def _preview(client, form: dict):
    response = client.post(URL, form)
    assert response.status_code == 200
    assert not response.context["form"].errors
    return response


def _confirm(client, form: dict, preview):
    fingerprint = preview.context["plan"].fingerprint
    return client.post(URL, {**form, "confirm": fingerprint})


def _outcomes(response) -> list[str]:
    return [item.outcome.value for item in response.context["plan"].items]


def _signups() -> list[tuple]:
    return list(
        Signup.objects.order_by("slot__date").values_list(
            "slot_id", "option_id", "admin_locked"
        )
    )


def _sign_up(data, slot, option, admin_locked=False):  # noqa: F811
    Signup.objects.create(
        slot=slot, student=data.student, option=option, admin_locked=admin_locked
    )


def test_form_is_shown(data, manager, client):  # noqa: F811
    response = client.get(URL)

    assert response.status_code == 200
    assert "Bulk assign" in response.content.decode()


def test_preview_saves_nothing_and_confirm_saves(data, manager, client):  # noqa: F811
    form = _form(data, admin_lock="on")
    preview = _preview(client, form)

    assert _outcomes(preview) == ["add", "add"]
    assert not Signup.objects.exists()

    assert _confirm(client, form, preview).status_code == 302
    assert _signups() == [
        (data.first_slot.pk, data.option.pk, True),
        (data.second_slot.pk, data.option.pk, True),
    ]
    assert [row.history_user for row in Signup.history.all()] == [manager] * 2


def test_replacement_is_called_out(data, manager, client, other):  # noqa: F811
    _sign_up(data, data.first_slot, other)
    form = _form(data)
    preview = _preview(client, form)

    assert _outcomes(preview) == ["replace", "add"]
    content = preview.content.decode()
    assert "1 existing assignment will be replaced" in content
    assert "facilitator Teacher" in content

    _confirm(client, form, preview)
    assert [option for _, option, _ in _signups()] == [data.option.pk] * 2


def test_replacement_can_be_turned_off(data, manager, client, other):  # noqa: F811
    _sign_up(data, data.first_slot, other)
    form = _form(data, replace="")
    preview = _preview(client, form)

    assert _outcomes(preview) == ["kept", "add"]
    assert "will be replaced" not in preview.content.decode()

    _confirm(client, form, preview)
    assert [option for _, option, _ in _signups()] == [other.pk, data.option.pk]


def test_locked_assignment_is_not_replaced(data, manager, client, other):  # noqa: F811
    _sign_up(data, data.first_slot, other, admin_locked=True)
    preview = _preview(client, _form(data))

    assert _outcomes(preview) == ["locked", "add"]


def test_unavailable_locked_assignment_is_replaced(data, manager, client, other):  # noqa: F811
    _sign_up(data, data.first_slot, other, admin_locked=True)
    other.not_available_on.add(data.first_slot)
    preview = _preview(client, _form(data, replace=""))

    assert _outcomes(preview) == ["replace", "add"]
    assert "(unavailable)" in preview.content.decode()


def test_same_option_is_locked_but_never_unlocked(data, manager, client):  # noqa: F811
    _sign_up(data, data.first_slot, data.option)
    _sign_up(data, data.second_slot, data.option, admin_locked=True)

    assert _outcomes(_preview(client, _form(data))) == ["unchanged", "unchanged"]

    form = _form(data, admin_lock="on")
    preview = _preview(client, form)
    assert _outcomes(preview) == ["lock", "unchanged"]

    _confirm(client, form, preview)
    assert [locked for *_, locked in _signups()] == [True, True]


def test_unavailable_slot_is_skipped(data, manager, client):  # noqa: F811
    data.option.not_available_on.add(data.first_slot)

    assert _outcomes(_preview(client, _form(data))) == ["unavailable", "add"]


@pytest.mark.parametrize(
    ("perms", "expected"), [((), "closed"), (("edit_past_lockout",), "add")]
)
def test_lockout(data, client, perms, expected):  # noqa: F811
    data.first_slot.editable_until = timezone.now() - timedelta(hours=1)
    data.first_slot.save()
    client.force_login(_user("assign_all_advisees", *perms))

    assert _outcomes(_preview(client, _form(data))) == [expected, "add"]


def test_lock_requires_permission(data, client):  # noqa: F811
    client.force_login(_user("assign_all_advisees"))
    form = _form(data, admin_lock="on")
    preview = _preview(client, form)
    _confirm(client, form, preview)

    assert [locked for *_, locked in _signups()] == [False, False]


def test_admin_only_option_requires_permission(data, manager, client):  # noqa: F811
    data.option.admin_only = True
    data.option.save()
    response = client.post(URL, _form(data))

    assert "option" in response.context["form"].errors


def test_weekdays_limit_the_slots(data, manager, client):  # noqa: F811
    form = _form(data, weekdays=[data.second_slot.date.weekday()])
    preview = _preview(client, form)

    assert [item.slot.id for item in preview.context["plan"].items] == [
        data.second_slot.pk
    ]


def test_changed_plan_is_not_saved(data, manager, client, other):  # noqa: F811
    form = _form(data)
    preview = _preview(client, form)
    _sign_up(data, data.first_slot, other)

    response = _confirm(client, form, preview)

    assert response.status_code == 200
    assert "Nothing was saved" in response.content.decode()
    assert _signups() == [(data.first_slot.pk, other.pk, False)]


def test_requires_permission(data, client):  # noqa: F811
    client.force_login(_user("assign_other_advisees"))

    assert client.get(URL).status_code == 403
    assert client.post(URL, _form(data)).status_code == 403
