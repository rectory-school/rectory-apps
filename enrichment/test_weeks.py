"""Tests for choosing a week and staying on it"""

from datetime import timedelta
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.urls import reverse

import blackbaud.models
from accounts.models import User
from enrichment import emails
from enrichment.models import EmailConfig, Slot
from enrichment.weeks import get_monday

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("static_files")]

THIS_WEEK = get_monday()
NEXT_WEEK = THIS_WEEK + timedelta(weeks=1)
LAST_WEEK = THIS_WEEK - timedelta(weeks=1)


@pytest.fixture()
def advisor(client) -> User:
    """A logged in advisor who can't do anything but assign their own advisees"""

    def create(model, **kwargs):
        return model.objects.create(sis_id=uuid4().hex, active=True, **kwargs)

    school = create(blackbaud.models.School, name="Middle School")
    course = create(blackbaud.models.Course, title="Advisory")
    section = create(
        blackbaud.models.Class, title="Advising", course=course, school=school
    )
    student = create(
        blackbaud.models.Student, given_name="Jimmy", family_name="Neutron"
    )
    student.schools.add(school)
    teacher = create(
        blackbaud.models.Teacher,
        given_name="Ada",
        family_name="Advisor",
        email="ada@example.org",
    )

    enrollment = {
        "section": section,
        "school": school,
        "begin_date": THIS_WEEK - timedelta(days=30),
        "end_date": THIS_WEEK + timedelta(days=30),
    }
    create(blackbaud.models.TeacherEnrollment, teacher=teacher, **enrollment)
    create(blackbaud.models.StudentEnrollment, student=student, **enrollment)
    blackbaud.models.AdvisoryCourse.objects.create(course=course)
    blackbaud.models.AdvisorySchool.objects.create(school=school)

    user = User.objects.create_user(email="ada@example.org")
    client.force_login(user)
    return user


@pytest.fixture()
def reporter(advisor) -> User:
    """The advisor, who can also read reports and so has a fuller menu"""

    advisor.user_permissions.add(Permission.objects.get(codename="view_reports"))
    return advisor


def week_path(name: str, week=None, **kwargs) -> str:
    if week:
        kwargs["week"] = week

    return reverse(name, kwargs=kwargs)


@pytest.mark.parametrize("week", [None, NEXT_WEEK])
def test_advisor_skips_the_menu_on_arrival(client, advisor, week):
    response = client.get(week_path("home", week))

    assert response.status_code == 302
    assert response.url == week_path("enrichment:assign", week)


@pytest.mark.parametrize("week", [None, NEXT_WEEK])
def test_advisor_can_go_back_to_the_menu(client, advisor, week):
    grid = client.get(week_path("enrichment:assign", week)).content.decode()
    menu = f"{week_path('home', week)}?menu"

    # Both the nav bar and the week heading
    assert grid.count(f'href="{menu}"') == 2
    assert client.get(menu).status_code == 200


def test_the_picker_reaches_weeks_on_both_sides(client, advisor):
    for week in (LAST_WEEK, NEXT_WEEK):
        Slot.objects.create(date=week + timedelta(days=2))

    content = client.get("/?menu").content.decode()

    assert f'href="{week_path("home", LAST_WEEK)}?menu"' in content
    assert f'href="{week_path("home", NEXT_WEEK)}?menu"' in content
    assert "This week" not in content


def test_the_list_is_one_school_year_and_the_arrows_go_further(client, advisor):
    long_ago = get_monday(THIS_WEEK - timedelta(weeks=104))
    Slot.objects.create(date=long_ago)

    content = client.get("/?menu").content.decode()

    # Once, for the previous week arrow
    assert content.count(f'href="{week_path("home", long_ago)}?menu"') == 1


def test_the_menu_stays_on_the_chosen_week(client, advisor):
    content = client.get(f"{week_path('home', NEXT_WEEK)}?menu").content.decode()

    assert f'href="{week_path("enrichment:assign", NEXT_WEEK)}"' in content
    # The way back to the current week leaves it out of the URL
    assert 'href="/?menu">This week</a>' in content


@pytest.mark.parametrize(
    "name",
    ["enrichment:student-destinations", "enrichment:location-rosters"],
)
def test_reports_show_the_week_in_the_url(client, reporter, name):
    Slot.objects.create(date=NEXT_WEEK + timedelta(days=2), title="Next week's")

    assert "Next week&#x27;s" not in client.get(week_path(name)).content.decode()
    content = client.get(week_path(name, NEXT_WEEK)).content.decode()
    assert f'href="{week_path("home", NEXT_WEEK)}?menu"' in content


def test_export_link_keeps_the_week(client, reporter):
    url = week_path("enrichment:location-rosters", NEXT_WEEK)
    export = week_path("enrichment:location-rosters-export", NEXT_WEEK)

    assert f'href="{export}"' in client.get(url).content.decode()
    assert NEXT_WEEK.isoformat() in client.get(export)["Content-Disposition"]


def test_a_day_redirects_to_its_week(client, advisor):
    day = NEXT_WEEK + timedelta(days=3)

    response = client.get(f"{week_path('home', day)}?menu")

    assert response.status_code == 302
    assert response.url == f"{week_path('home', NEXT_WEEK)}?menu"


def test_an_impossible_date_is_not_found(client, advisor):
    assert client.get("/enrichment/assign/2026-02-30/").status_code == 404


@pytest.mark.parametrize("report", ["unassigned_advisor", "unassigned_admin"])
def test_reminders_link_to_the_week_they_are_about(advisor, report):
    cfg = EmailConfig(report=report)
    slot = Slot.objects.create(date=NEXT_WEEK + timedelta(days=2))
    view = {
        "unassigned_advisor": "enrichment:assign",
        "unassigned_admin": "enrichment:assign-unassigned",
    }[report]

    (message,) = getattr(emails, report)(cfg, {slot})

    assert week_path(view, NEXT_WEEK) in message.message_text
    assert week_path(view, NEXT_WEEK) in (message.message_html or "")
