"""When scheduled emails are sent.

Each schedule has a matching job in .do/app.yaml, which a test keeps in step.
Times are Eastern.
"""

from typing import NamedTuple


class Schedule(NamedTuple):
    label: str
    cron: str


SCHEDULES = {
    "tue_wed_fri_5am": Schedule("Tuesday, Wednesday, Friday at 5:00", "0 5 * * 2,3,5"),
    "tue_wed_8am": Schedule("Tuesday, Wednesday at 8:00", "0 8 * * 2,3"),
    "mon_wed_fri_10am": Schedule(
        "Monday, Wednesday, Friday at 10:00", "0 10 * * 1,3,5"
    ),
    "mon_10am": Schedule("Monday at 10:00", "0 10 * * 1"),
    "mon_2pm": Schedule("Monday at 14:00", "0 14 * * 1"),
}

SCHEDULE_CHOICES = tuple((key, value.label) for key, value in SCHEDULES.items())
