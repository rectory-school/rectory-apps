"""Tests for the home page, the header, and the URLs that used to lead elsewhere"""

from datetime import timedelta
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.urls import reverse
from django.utils import timezone
from pytest_django.asserts import assertRedirects

import blackbaud.models
from accounts.models import User

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("static_files")]


def _give_advisee(email: str) -> None:
    """Make the teacher with this email somebody's advisor"""

    def create(model, **kwargs):
        return model.objects.create(sis_id=uuid4().hex, active=True, **kwargs)

    today = timezone.now().date()
    school = create(blackbaud.models.School, name="Middle School")
    course = create(blackbaud.models.Course, title="Advisory")
    section = create(
        blackbaud.models.Class, title="Advising", course=course, school=school
    )
    student = create(blackbaud.models.Student, given_name="A", family_name="Student")
    student.schools.add(school)
    teacher = create(
        blackbaud.models.Teacher, given_name="A", family_name="Teacher", email=email
    )

    enrollment = {
        "section": section,
        "school": school,
        "begin_date": today - timedelta(days=1),
        "end_date": today + timedelta(days=1),
    }
    create(blackbaud.models.StudentEnrollment, student=student, **enrollment)
    create(blackbaud.models.TeacherEnrollment, teacher=teacher, **enrollment)

    blackbaud.models.AdvisorySchool.objects.create(school=school)
    blackbaud.models.AdvisoryCourse.objects.create(course=course)


def _user(*codenames: str) -> User:
    user = User.objects.create(email="user@example.org")
    user.user_permissions.add(
        *Permission.objects.filter(
            content_type__app_label="enrichment", codename__in=codenames
        )
    )
    return user


def test_home_requires_login(client):
    assertRedirects(
        client.get("/"),
        "/accounts/login/?next=/",
        fetch_redirect_response=False,
    )


def test_advisor_goes_straight_to_their_advisees(client):
    _give_advisee("User@Example.org")
    client.force_login(_user())

    assertRedirects(client.get("/"), reverse("enrichment:assign"))


@pytest.mark.parametrize(
    "codename", ["assign_all_advisees", "assign_other_advisees", "view_reports"]
)
def test_advisor_with_other_permissions_gets_the_menu(client, codename: str):
    _give_advisee("user@example.org")
    client.force_login(_user(codename))

    content = client.get("/").content.decode()

    assert f'href="{reverse("enrichment:assign")}"' in content


def test_nothing_to_do_is_explained(client):
    client.force_login(_user())

    content = client.get("/").content.decode()

    assert "You don't have any advisees" in content


@pytest.mark.parametrize("is_staff", [False, True])
def test_admin_link_is_only_for_staff(client, is_staff: bool):
    user = _user()
    user.is_staff = is_staff
    user.save()
    client.force_login(user)

    content = client.get("/").content.decode()

    assert ('href="/admin/"' in content) == is_staff
    assert 'href="/accounts/logout/?next=/"' in content


def test_header_escapes_user_name(client):
    user = _user()
    user.first_name = "<b>A</b>"
    user.last_name = "B"
    user.save()
    client.force_login(user)

    content = client.get("/").content.decode()

    assert "<b>A" not in content
    assert "&lt;b&gt;A&lt;/b&gt;" in content


@pytest.mark.parametrize(
    "old,new",
    [
        ("/enrichment/", "/"),
        ("/blackbaud/", "/admin/blackbaud/advisorycourse/advisees/"),
        ("/blackbaud/reports/advisors/", "/admin/blackbaud/advisorycourse/advisees/"),
    ],
)
def test_old_urls_redirect(client, old: str, new: str):
    assertRedirects(
        client.get(old), new, status_code=301, fetch_redirect_response=False
    )
