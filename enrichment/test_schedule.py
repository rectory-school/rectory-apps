"""Tests for when report emails are due"""

from datetime import datetime, time
from zoneinfo import ZoneInfo

import pytest

from enrichment.models import EmailConfig

EASTERN = ZoneInfo("America/New_York")


def _at(day: int, hour: int, minute: int = 0) -> datetime:
    """A time in the week of Monday, January 4th 2027"""

    return datetime(2027, 1, day, hour, minute, tzinfo=EASTERN)


@pytest.mark.parametrize(
    ("now", "last_sent", "expected"),
    [
        # Before the time on a scheduled day
        (_at(4, 9, 5), None, _at(4, 10)),
        # Due, including after ticks have been missed
        (_at(4, 10, 5), None, _at(4, 10)),
        (_at(4, 22, 5), None, _at(4, 10)),
        # Already sent today
        (_at(4, 11, 5), _at(4, 10, 5), _at(6, 10)),
        # A day that was missed entirely is skipped
        (_at(5, 10, 5), _at(1, 10, 5), _at(6, 10)),
    ],
)
def test_next_send(now: datetime, last_sent: datetime | None, expected: datetime):
    cfg = EmailConfig(
        time=time(10),
        timezone="America/New_York",
        last_sent=last_sent,
        monday=True,
        tuesday=False,
        wednesday=True,
        thursday=False,
        friday=True,
        saturday=False,
        sunday=False,
    )

    assert cfg.next_send(now) == expected


def test_no_weekdays_is_never_sent():
    cfg = EmailConfig(
        time=time(10),
        **dict.fromkeys(
            [
                "monday",
                "tuesday",
                "wednesday",
                "thursday",
                "friday",
                "saturday",
                "sunday",
            ],
            False,
        ),
    )

    assert cfg.next_send(_at(4, 10)) is None
