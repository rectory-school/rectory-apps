"""Tests for the enrichment admin"""

from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.urls import reverse
from django.utils import timezone

import blackbaud.models
from conftest import static_files_context
from enrichment.models import Option, Signup, Slot

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True, scope="module")
def _static_files():
    """Collecting the static files is slow, so only do it once for these tests"""

    with static_files_context():
        yield


@pytest.fixture()
def data() -> SimpleNamespace:
    """Two slots, along with a student and option that can be used on them"""

    today = timezone.now().date()
    teacher = blackbaud.models.Teacher.objects.create(
        sis_id=uuid4().hex, active=True, given_name="Adam", family_name="Peacock"
    )

    return SimpleNamespace(
        slot=Slot.objects.create(date=today),
        other_slot=Slot.objects.create(date=today + timedelta(days=40)),
        option=Option.objects.create(
            teacher=teacher, location="Library", start_date=today
        ),
        student=blackbaud.models.Student.objects.create(
            sis_id=uuid4().hex, active=True, given_name="Jimmy", family_name="Neutron"
        ),
    )


def _sign_up(data: SimpleNamespace, slot: Slot) -> Signup:
    return Signup.objects.create(
        slot=slot, option=data.option, student=data.student, admin_locked=False
    )


def _delete(client, *slots: Slot, bulk: bool):
    """Confirm the deletion of slots, either from the list or a slot's own page"""

    if bulk:
        return client.post(
            reverse("admin:enrichment_slot_changelist"),
            {
                "action": "delete_selected",
                "_selected_action": [slot.pk for slot in slots],
                "post": "yes",
            },
        )

    (slot,) = slots
    return client.post(
        reverse("admin:enrichment_slot_delete", args=[slot.pk]), {"post": "yes"}
    )


@pytest.mark.parametrize("bulk", [False, True])
def test_unused_slot_can_be_deleted(data, client, superuser, bulk):
    client.force_login(superuser)

    assert _delete(client, data.slot, bulk=bulk).status_code == 302
    assert list(Slot.objects.all()) == [data.other_slot]


@pytest.mark.parametrize("bulk", [False, True])
def test_slot_with_signups_cannot_be_deleted(data, client, superuser, bulk):
    _sign_up(data, data.slot)
    client.force_login(superuser)
    response = _delete(client, data.slot, bulk=bulk)

    assert response.status_code == 200
    assert "Jimmy Neutron" in response.content.decode()
    assert Slot.objects.count() == 2
    assert Signup.objects.count() == 1


@pytest.mark.parametrize("bulk", [False, True])
def test_slot_with_exclusive_option_cannot_be_deleted(data, client, superuser, bulk):
    data.option.only_available_on.add(data.slot)
    client.force_login(superuser)
    response = _delete(client, data.slot, bulk=bulk)

    assert response.status_code == 200
    assert "Option exclusive to this slot" in response.content.decode()
    assert Slot.objects.count() == 2


def test_all_slots_of_exclusive_option_cannot_be_deleted_together(
    data, client, superuser
):
    data.option.only_available_on.add(data.slot, data.other_slot)
    client.force_login(superuser)
    response = _delete(client, data.slot, data.other_slot, bulk=True)

    assert response.status_code == 200
    assert Slot.objects.count() == 2


def test_signups_can_be_found_by_slot_date(data, client, superuser):
    signup = _sign_up(data, data.slot)
    _sign_up(data, data.other_slot)
    client.force_login(superuser)

    day = data.slot.date
    response = client.get(
        reverse("admin:enrichment_signup_changelist"),
        {
            "slot__date__year": day.year,
            "slot__date__month": day.month,
            "slot__date__day": day.day,
        },
    )

    assert response.status_code == 200
    assert list(response.context["cl"].queryset) == [signup]
