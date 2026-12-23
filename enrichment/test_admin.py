from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest
from django.urls import reverse
from django.utils import timezone

from enrichment.models import EditConfig, Slot

# A Friday
SLOT_DATE = date(2030, 3, 15)


def local(day: int, hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(
        2030, 3, day, hour, minute, second, tzinfo=timezone.get_current_timezone()
    )


@pytest.fixture(autouse=True)
def school_timezone(settings):
    # Away from UTC, so a lockout time taken as UTC would be caught
    settings.TIME_ZONE = str(ZoneInfo("America/New_York"))


@pytest.mark.django_db
def test_new_slot_without_lockout_time_locks_the_night_before(admin_client):
    response = admin_client.post(
        reverse("admin:enrichment_slot_add"),
        {
            "date": SLOT_DATE.isoformat(),
            "title": "",
            "editable_until_0": "",
            "editable_until_1": "",
            "active": "on",
        },
    )

    assert response.status_code == 302
    assert Slot.objects.get().editable_until == local(14, 23, 59, 59)


@pytest.mark.django_db
def test_reset_edit_time_uses_the_weekday_config(admin_client):
    EditConfig.objects.create(
        weekday=SLOT_DATE.weekday(), days_before=2, time=time(15, 30)
    )
    slot = Slot.objects.create(date=SLOT_DATE)

    response = admin_client.post(
        reverse("admin:enrichment_slot_changelist"),
        {"action": "reset_edit_time", "_selected_action": [slot.pk]},
    )

    assert response.status_code == 302
    slot.refresh_from_db()
    assert slot.editable_until == local(13, 15, 30)
