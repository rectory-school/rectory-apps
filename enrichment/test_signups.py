"""Tests for signups, including those for options that are not available"""

import json
import re
from datetime import datetime, time, timedelta
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.contrib.auth.models import Permission
from django.contrib.messages import get_messages
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

import blackbaud.models
from accounts.models import User
from enrichment import emails
from enrichment.models import EmailConfig, LocationOverride, Option, Signup, Slot
from enrichment.slots import GridGenerator
from enrichment.views import get_monday

pytestmark = pytest.mark.django_db


@pytest.fixture()
def data() -> SimpleNamespace:
    """A student with an advisor, a facilitator's option, and two upcoming slots"""

    now = timezone.now()
    today = now.date()

    def create(model, **kwargs):
        return model.objects.create(sis_id=uuid4().hex, active=True, **kwargs)

    school = create(blackbaud.models.School, name="Middle School")
    course = create(blackbaud.models.Course, title="Advisory")
    section = create(
        blackbaud.models.Class, title="Advising", course=course, school=school
    )
    student = create(
        blackbaud.models.Student,
        given_name="Jimmy",
        family_name="Neutron",
        email="student@example.org",
    )
    student.schools.add(school)
    advisor, facilitator = (
        create(
            blackbaud.models.Teacher,
            given_name=name,
            family_name="Teacher",
            email=f"{name}@example.org",
        )
        for name in ("advisor", "facilitator")
    )

    enrollment = {
        "section": section,
        "school": school,
        "begin_date": today - timedelta(days=30),
        "end_date": today + timedelta(days=30),
    }
    create(blackbaud.models.TeacherEnrollment, teacher=advisor, **enrollment)
    create(blackbaud.models.StudentEnrollment, student=student, **enrollment)
    blackbaud.models.AdvisoryCourse.objects.create(course=course)
    blackbaud.models.AdvisorySchool.objects.create(school=school)

    first_slot, second_slot = (
        Slot.objects.create(
            date=today + timedelta(days=days), editable_until=now + timedelta(days=1)
        )
        for days in (2, 3)
    )

    return SimpleNamespace(
        student=student,
        first_slot=first_slot,
        second_slot=second_slot,
        option=Option.objects.create(
            teacher=facilitator,
            location="Library",
            start_date=today - timedelta(days=30),
        ),
        cfg=EmailConfig.objects.create(
            report="facilitator_signups",
            from_name="Enrichment",
            from_address="server@example.org",
            time=time(1),
            end=14,
            monday=True,
            tuesday=True,
            wednesday=True,
            thursday=True,
            friday=True,
            saturday=True,
            sunday=True,
        ),
    )


def _sign_up(data: SimpleNamespace, slot: Slot):
    Signup.objects.create(
        slot=slot, student=data.student, option=data.option, admin_locked=False
    )


def _facilitator_rosters(data: SimpleNamespace) -> dict[int, list[str]]:
    """Student names by slot ID, from the single facilitator's email"""

    slots = {data.first_slot, data.second_slot}
    (msg,) = emails.facilitator_signups(data.cfg, slots)
    return {
        entry.slot.id: [student.name for student in entry.students]
        for entry in msg.context["entries"]
    }


def test_facilitator_signup_is_listed_on_its_own_slot(data):
    _sign_up(data, data.first_slot)

    assert _facilitator_rosters(data) == {
        data.first_slot.pk: ["Jimmy Neutron"],
        data.second_slot.pk: [],
    }


def test_facilitator_option_ending_before_last_slot(data):
    data.option.end_date = data.first_slot.date
    data.option.save()
    _sign_up(data, data.first_slot)

    assert _facilitator_rosters(data) == {data.first_slot.pk: ["Jimmy Neutron"]}


def test_facilitator_skips_unavailable_signup(data):
    _sign_up(data, data.first_slot)
    data.option.not_available_on.add(data.first_slot)

    assert _facilitator_rosters(data) == {data.second_slot.pk: []}


def test_exclusive_option_unavailable_when_its_slot_is_not_in_grid(data):
    data.option.only_available_on.add(data.first_slot)

    for slot, expected in ((data.first_slot, 1), (data.second_slot, 0)):
        grid = GridGenerator(None, [slot], [data.student])
        assert len(grid.options_by_slot[grid.slots[0]]) == expected


def test_assign_rejects_option_exclusive_to_another_slot(data, client, superuser):
    data.option.only_available_on.add(data.first_slot)
    client.force_login(superuser)

    def assign(slot: Slot) -> dict:
        response = client.post(
            reverse("enrichment:assign-save"),
            json.dumps(
                {
                    "slot_id": slot.pk,
                    "student_id": data.student.pk,
                    "option_id": data.option.pk,
                }
            ),
            content_type="application/json",
        )
        return response.json()

    assert assign(data.second_slot) == {
        "success": False,
        "code": "option-not-applicable",
    }
    assert not Signup.objects.exists()
    assert assign(data.first_slot) == {"success": True}


def test_assign_when_logged_out(data, client):
    """The grid needs to be told, rather than redirected to the login page"""

    response = client.post(
        reverse("enrichment:assign-save"),
        {
            "slot_id": data.first_slot.pk,
            "student_id": data.student.pk,
            "option_id": data.option.pk,
        },
        content_type="application/json",
    )

    assert response.status_code == 401
    assert response.json() == {"success": False, "code": "not-logged-in"}
    assert not Signup.objects.exists()


@pytest.fixture()
def unavailable(data) -> SimpleNamespace:
    """The data with the student signed up for an option that was then excluded"""

    _sign_up(data, data.first_slot)
    data.option.not_available_on.add(data.first_slot)
    return data


def _render(data: SimpleNamespace, report: str) -> list[str]:
    """The text and HTML of every message in a report for the first slot"""

    msgs = list(getattr(emails, report)(data.cfg, {data.first_slot}))
    return [body for msg in msgs for body in (msg.message_text, msg.message_html)]


@pytest.mark.parametrize(
    ("report", "expected"),
    [
        ("advisee_signups", "You were not assigned an enrichment session"),
        ("advisor_signups", "Please contact the education office"),
        ("unassigned_advisor", "Jimmy Neutron"),
        ("unassigned_admin", "Jimmy Neutron"),
    ],
)
def test_unavailable_signup_is_unassigned_in_emails(unavailable, report, expected):
    bodies = _render(unavailable, report)

    assert len(bodies) == 2
    for body in bodies:
        assert expected in body
        assert "facilitator Teacher" not in body


def test_available_signup_is_not_reported_as_unassigned(data):
    _sign_up(data, data.first_slot)

    assert _render(data, "unassigned_advisor") == []
    for body in _render(data, "unassigned_admin"):
        assert "Jimmy Neutron" not in body


@pytest.mark.parametrize(
    "report",
    ["all_signups", "advisee_signups", "advisor_signups", "facilitator_signups"],
)
def test_emails_use_overridden_location(data, report):
    _sign_up(data, data.first_slot)
    LocationOverride.objects.create(
        slot=data.first_slot, option=data.option, location="Gym"
    )

    bodies = _render(data, report)

    assert len(bodies) == 2
    for body in bodies:
        assert "Gym" in body
        assert "Library" not in body
        assert "Jimmy" in body


def test_location_override_outside_of_grid(data):
    LocationOverride.objects.create(
        slot=data.second_slot, option=data.option, location="Gym"
    )
    grid = GridGenerator(None, [data.first_slot], [data.student])

    ((entry,),) = grid.roster.values()
    assert entry.location == "Library"


def _report(data: SimpleNamespace, client, name: str):
    response = client.get(
        reverse(f"enrichment:{name}"), {"date": data.first_slot.date.isoformat()}
    )
    assert response.status_code == 200
    return response


@pytest.mark.usefixtures("static_files")
def test_student_destinations_unavailable_signup(unavailable, client, superuser):
    client.force_login(superuser)
    response = _report(unavailable, client, "student-destinations")

    ((_, bad_signups),) = response.context["badly_assigned"]
    assert [signup.student.name for signup in bad_signups] == ["Jimmy Neutron"]

    _, rows = response.context["by_student"][0]
    assert [row.valid_selection for row in rows] == [None]


@pytest.mark.usefixtures("static_files")
def test_location_rosters_unavailable_signup(unavailable, client, superuser):
    client.force_login(superuser)
    response = _report(unavailable, client, "location-rosters")

    _, entries, unassigned = response.context["by_option"][0]
    assert entries == []
    assert [student.name for student in unassigned] == ["Jimmy Neutron"]


def test_weekly_report_url_redirects_with_its_date(client):
    response = client.get("/enrichment/reports/weekly/?date=2026-01-05")

    assert response.status_code == 301
    assert response.url == "/enrichment/reports/students/?date=2026-01-05"


@pytest.mark.usefixtures("static_files")
def test_location_rosters_show_admin_only_signup_to_all_viewers(data, client):
    data.option.admin_only = True
    data.option.save()
    _sign_up(data, data.first_slot)

    viewer = User.objects.create(email="viewer@example.org")
    viewer.user_permissions.add(Permission.objects.get(codename="view_reports"))
    client.force_login(viewer)
    response = _report(data, client, "location-rosters")

    _, (entry,), unassigned = response.context["by_option"][0]
    assert [student.name for student in entry.students] == ["Jimmy Neutron"]
    assert unassigned == []


@pytest.mark.usefixtures("static_files")
def test_unassigned_view_includes_unavailable_signup(data, client, superuser):
    client.force_login(superuser)
    data.second_slot.delete()
    _sign_up(data, data.first_slot)
    url = reverse("enrichment:assign-unassigned")
    params = {"date": data.first_slot.date.isoformat()}

    # Redirected to the index, since there is nobody to assign
    assert client.get(url, params).status_code == 302

    data.option.not_available_on.add(data.first_slot)
    response = client.get(url, params)

    assert response.status_code == 200
    content = response.content.decode()
    assert "facilitator Teacher (unavailable)" in content
    assert 'data-unavailable="1"' in content


@pytest.mark.usefixtures("static_files")
@pytest.mark.parametrize("lock", ["admin_locked", "admin_only"])
def test_advisor_can_replace_locked_signup_only_if_unavailable(data, client, lock):
    _sign_up(data, data.first_slot)
    if lock == "admin_locked":
        Signup.objects.update(admin_locked=True)
    else:
        data.option.admin_only = True
        data.option.save()

    replacement = Option.objects.create(
        teacher=data.option.teacher,
        location="Gym",
        start_date=data.option.start_date,
    )
    client.force_login(User.objects.create(email="advisor@example.org"))

    def save() -> dict:
        return client.post(
            reverse("enrichment:assign-save"),
            json.dumps(
                {
                    "slot_id": data.first_slot.pk,
                    "student_id": data.student.pk,
                    "option_id": replacement.pk,
                }
            ),
            content_type="application/json",
        ).json()

    assert save() == {"success": False, "code": "slot-not-editable"}

    data.option.not_available_on.add(data.first_slot)
    response = client.get(
        reverse("enrichment:assign"), {"date": data.first_slot.date.isoformat()}
    )
    grid = response.context["grid"]
    assert grid.rows[0].slots[0].editable

    assert save() == {"success": True}
    signup = Signup.objects.get()
    assert signup.option == replacement
    assert not signup.admin_locked


def _save_option(data: SimpleNamespace, client, **changes) -> list[str]:
    """Save the option in the admin, and return the warnings that were shown"""

    form = {
        "teacher": data.option.teacher_id,
        "location": data.option.location,
        "start_date": data.option.start_date.isoformat(),
        **changes,
    }
    response = client.post(
        reverse("admin:enrichment_option_change", args=[data.option.pk]), form
    )
    assert response.status_code == 302
    return _warnings(response)


def _warnings(response) -> list[str]:
    return [
        str(message)
        for message in get_messages(response.wsgi_request)
        if message.level_tag == "warning"
    ]


def test_warning_when_option_with_signup_is_excluded(data, client, superuser):
    _sign_up(data, data.first_slot)
    client.force_login(superuser)

    assert _save_option(data, client) == []

    (warning,) = _save_option(data, client, not_available_on=[data.first_slot.pk])
    day = data.first_slot.date
    monday = day - timedelta(days=day.weekday())
    url = reverse("enrichment:assign-unassigned")
    assert f'href="{url}?date={monday.isoformat()}"' in warning
    assert "1 student<" in warning
    assert Signup.objects.count() == 1


def test_warning_when_option_becomes_exclusive_to_another_slot(data, client, superuser):
    _sign_up(data, data.first_slot)
    client.force_login(superuser)

    slots = [data.second_slot.pk]
    assert len(_save_option(data, client, only_available_on=slots)) == 1


def test_no_link_in_warning_without_assign_permission(data, client):
    _sign_up(data, data.first_slot)
    user = User.objects.create(email="staff@example.org", is_staff=True)
    user.user_permissions.add(Permission.objects.get(codename="change_option"))
    client.force_login(user)

    (warning,) = _save_option(data, client, not_available_on=[data.first_slot.pk])
    assert "1 student" in warning
    assert "href" not in warning


def test_no_warning_for_past_signups(data, client, superuser):
    data.first_slot.date = timezone.localdate() - timedelta(days=1)
    data.first_slot.save()
    _sign_up(data, data.first_slot)
    client.force_login(superuser)

    slots = [data.first_slot.pk]
    assert _save_option(data, client, not_available_on=slots) == []


def test_warning_escapes_option(data, client, superuser):
    _sign_up(data, data.first_slot)
    client.force_login(superuser)

    (warning,) = _save_option(
        data, client, location="<b>Gym</b>", not_available_on=[data.first_slot.pk]
    )
    assert "&lt;b&gt;Gym" in warning


def test_warning_when_setting_end_date_in_bulk(data, client, superuser):
    _sign_up(data, data.first_slot)
    client.force_login(superuser)

    # Filtering by the end date means the option isn't in the list after the update
    response = client.post(
        reverse("admin:enrichment_option_changelist") + "?end_date__isnull=True",
        {"action": "disable_today", "_selected_action": [data.option.pk]},
    )

    assert response.status_code == 302
    data.option.refresh_from_db()
    assert data.option.end_date is not None
    assert len(_warnings(response)) == 1


@pytest.mark.usefixtures("static_files")
@pytest.mark.parametrize("view", ["assign-all", "assign-student"])
def test_grid_page_defines_the_icons_it_uses(data, client, superuser, view):
    _sign_up(data, data.first_slot)
    Signup.objects.update(admin_locked=True)
    client.force_login(superuser)
    kwargs = {"student_id": data.student.pk} if view == "assign-student" else {}

    response = client.get(
        reverse(f"enrichment:{view}", kwargs=kwargs),
        {"date": data.first_slot.date.isoformat()},
    )
    content = response.content.decode()

    used = set(re.findall(r'<use href="#([\w-]+)"', content))
    assert used == {"icon-edit", "icon-lock"}
    # The spinner is only ever added by the script
    assert used | {"icon-spinner"} <= set(re.findall(r'<symbol id="([\w-]+)"', content))


@pytest.mark.usefixtures("static_files")
def test_grid_script_is_only_loaded_on_grid_pages(data, client, superuser):
    client.force_login(superuser)

    content = client.get(reverse("enrichment:assign-bulk")).content.decode()

    assert "slot_grid_item" not in content


@pytest.mark.usefixtures("static_files")
def test_grid_title_escapes_names(data, client, superuser):
    data.student.given_name = "<b>Jimmy</b>"
    data.student.save()
    client.force_login(superuser)

    content = client.get(
        reverse("enrichment:assign-student", kwargs={"student_id": data.student.pk})
    ).content.decode()

    assert "<b>Jimmy" not in content
    assert "<h1>&lt;b&gt;Jimmy" in content


@pytest.mark.parametrize(
    "honorific,override,expected",
    [
        ("", "", "Pat Smith"),
        ("Dr", "", "Dr. Smith"),
        ("Dr.", "", "Dr. Smith"),
        ("Miss", "", "Miss Smith"),
        ("Dr", "Coach Pat", "Coach Pat"),
    ],
)
def test_student_destinations_use_formal_name(
    data, client, superuser, static_files, honorific, override, expected
):
    teacher = data.option.teacher
    teacher.given_name = "Pat"
    teacher.family_name = "Smith"
    teacher.honorific = honorific
    teacher.formal_name_override = override
    teacher.save()
    _sign_up(data, data.first_slot)
    client.force_login(superuser)

    content = client.get(
        reverse("enrichment:student-destinations"),
        {"date": data.first_slot.date.isoformat()},
    ).content.decode()

    assert f"{expected} in Library" in content


@pytest.mark.parametrize("signed_up,count", [(False, 1), (True, 0)])
def test_menu_counts_unassigned_students(
    data, client, superuser, static_files, signed_up: bool, count: int
):
    monday = get_monday()
    Slot.objects.all().delete()
    slot = Slot.objects.create(date=monday + timedelta(days=2))
    if signed_up:
        _sign_up(data, slot)
    client.force_login(superuser)

    context = client.get("/").context

    assert context["unassigned_count"] == count


@pytest.mark.parametrize("signed_up,count", [(False, 1), (True, 0)])
def test_menu_counts_own_unassigned_advisees(
    data, client, static_files, signed_up: bool, count: int
):
    Slot.objects.all().delete()
    slot = Slot.objects.create(date=get_monday() + timedelta(days=2))
    if signed_up:
        _sign_up(data, slot)
    # Someone with only their advisees skips the menu, so give them a report too
    user = User.objects.create(email="advisor@example.org")
    user.user_permissions.add(Permission.objects.get(codename="view_reports"))
    client.force_login(user)

    context = client.get("/").context

    assert context["own_unassigned_count"] == count
    assert context["unassigned_count"] is None


def test_menu_does_not_count_a_week_without_slots(
    data, client, superuser, static_files
):
    Slot.objects.all().delete()
    client.force_login(superuser)

    content = client.get("/").content.decode()

    assert "Nothing scheduled this week" in content


@pytest.mark.usefixtures("static_files")
def test_location_rosters_export(data, client, superuser):
    # Text that a spreadsheet would otherwise run
    LocationOverride.objects.create(
        slot=data.first_slot, option=data.option, location="=1+1"
    )
    _sign_up(data, data.first_slot)
    client.force_login(superuser)

    response = _report(data, client, "location-rosters-export")
    sheet = load_workbook(BytesIO(response.content))["Rosters"]

    header, row = sheet.iter_rows()
    assert [cell.value for cell in header] == [
        "Date",
        "Facilitator",
        "Location",
        "Student",
    ]
    day = row[0].value
    assert isinstance(day, datetime)
    assert day.date() == data.first_slot.date
    assert [cell.value for cell in row[1:]] == [
        "facilitator Teacher",
        "=1+1",
        "Jimmy Neutron",
    ]
    assert row[2].data_type == "s"


def test_location_rosters_export_requires_permission(client):
    client.force_login(User.objects.create(email="user@example.org"))

    response = client.get(reverse("enrichment:location-rosters-export"))

    assert response.status_code == 403
