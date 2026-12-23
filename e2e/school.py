"""A small made-up school for the end-to-end tests

One advisor has two advisees, and there are two facilitators to send them to, on
two days next week.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from uuid import uuid4

from django.contrib.auth.models import Permission
from django.utils import timezone

from accounts.models import User
from blackbaud import models as sis
from enrichment.models import EMAIL_REPORT_CHOICES, EmailConfig, Option, Slot
from enrichment.weeks import current_week

# Only ever used against a test database
PASSWORD = "end-to-end-password"


@dataclass
class School:
    advisor: User
    office: User
    week: date
    monday: Slot
    wednesday: Slot
    library: Option
    gym: Option


def _sis(model, **fields):
    return model.objects.create(sis_id=uuid4().hex, active=True, **fields)


def _teacher(given_name: str, family_name: str) -> sis.Teacher:
    email = f"{given_name}.{family_name}@example.org".lower()
    return _sis(
        sis.Teacher, given_name=given_name, family_name=family_name, email=email
    )


def _user(email: str, *permissions: str) -> User:
    user = User.objects.create_user(email=email, password=PASSWORD)
    user.user_permissions.set(
        Permission.objects.get(content_type__app_label="enrichment", codename=name)
        for name in permissions
    )
    return user


def _slot(day: date) -> Slot:
    locks_at = datetime.combine(day, time(8), tzinfo=timezone.get_current_timezone())
    return Slot.objects.create(date=day, editable_until=locks_at)


def build_school() -> School:
    today = timezone.localdate()
    enrolled = {
        "begin_date": today - timedelta(days=30),
        "end_date": today + timedelta(days=60),
    }

    upper_school = _sis(sis.School, name="Upper School")
    advisory = _sis(sis.Course, title="Advisory")
    sis.AdvisoryCourse.objects.create(course=advisory)
    sis.AdvisorySchool.objects.create(school=upper_school)

    advisor = _teacher("Ada", "Lovelace")
    section = _sis(
        sis.Class, title="Lovelace advisory", course=advisory, school=upper_school
    )
    _sis(
        sis.TeacherEnrollment,
        section=section,
        teacher=advisor,
        school=upper_school,
        **enrolled,
    )

    for given_name, family_name in (("Grace", "Hopper"), ("Alan", "Turing")):
        student = _sis(
            sis.Student,
            given_name=given_name,
            family_name=family_name,
            email=f"{given_name}.{family_name}@students.example.org".lower(),
        )
        student.schools.add(upper_school)
        _sis(
            sis.StudentEnrollment,
            section=section,
            student=student,
            school=upper_school,
            **enrolled,
        )

    # Next week, so that the slots are still open whatever day the test runs on
    week = current_week() + timedelta(days=7)

    return School(
        advisor=_user(advisor.email),
        office=_user(
            "office@example.org",
            "assign_all_advisees",
            "set_admin_locked",
            "view_reports",
        ),
        week=week,
        monday=_slot(week),
        wednesday=_slot(week + timedelta(days=2)),
        library=Option.objects.create(
            teacher=_teacher("Katherine", "Johnson"), location="Library"
        ),
        gym=Option.objects.create(
            teacher=_teacher("Edsger", "Dijkstra"), location="Gym"
        ),
    )


def email_every_report() -> None:
    """Set up every report to be due now, covering the next two weeks"""

    for report, _ in EMAIL_REPORT_CHOICES:
        config = EmailConfig.objects.create(
            report=report,
            from_name="Enrichment",
            from_address="enrichment@example.org",
            start=0,
            end=14,
            # Midnight has always passed, so these are due whenever the test runs
            time=time(0),
            monday=True,
            tuesday=True,
            wednesday=True,
            thursday=True,
            friday=True,
            saturday=True,
            sunday=True,
        )

        # The reports without a recipient of their own go to the office
        if report in ("all_signups", "unassigned_admin"):
            config.addresses.create(
                field="to", name="Office", address="office@example.org"
            )
