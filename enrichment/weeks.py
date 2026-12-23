"""Weeks, which are identified by their Monday, and the URLs that carry them"""

from datetime import date, timedelta
from typing import Any

from django.urls import register_converter, reverse


class WeekConverter:
    """A date in a URL, as yyyy-mm-dd"""

    regex = r"\d{4}-\d{2}-\d{2}"

    def to_python(self, value: str) -> date:
        # A ValueError for an impossible date makes the URL not match
        return date.fromisoformat(value)

    def to_url(self, value: date) -> str:
        return value.isoformat()


register_converter(WeekConverter, "week")


def get_monday(d: date) -> date:
    # Since Monday is 0 this logic works
    return d - timedelta(days=d.weekday())


def current_week(today: date | None = None) -> date:
    """The Monday of the week to show when none has been chosen

    At the weekend that's the coming week, which is what people are assigning.
    """

    today = today or date.today()

    # Two days on, a Saturday or Sunday has become the following week
    if today.weekday() >= 5:
        today += timedelta(days=2)

    return get_monday(today)


def school_year(d: date) -> int:
    """The calendar year that a date's school year began in, counting from July"""

    return d.year if d.month >= 7 else d.year - 1


def week_url(view_name: str, week: date | None, **kwargs: Any) -> str:
    """The URL for one week, or the one that follows the current week if None"""

    if week:
        kwargs["week"] = week

    return reverse(view_name, kwargs=kwargs)


def home_url(week: date | None) -> str:
    """The home page, without skipping straight to an advisor's advisees"""

    return week_url("home", week) + "?menu"
