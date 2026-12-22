"""Tests for signups, including those for options that are not available"""

import json
from datetime import time, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.urls import reverse
from django.utils import timezone

import blackbaud.models
from enrichment import emails, jobs
from enrichment.models import EmailConfig, Option, Signup, Slot
from enrichment.slots import GridGenerator
from stored_mail.models import OutgoingMessage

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
        concrete.slot.id: [student.name for student in students]
        for concrete, students in msg.context["options"]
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


def test_failed_email_job_leaves_no_messages(data, monkeypatch):
    EmailConfig.objects.update(created_at=timezone.now() - timedelta(days=3))

    def fail_after_first(cfg, slots):
        yield emails.OutgoingEmail(
            cfg=cfg,
            template_name="advisee_signups",
            context={"student": data.student, "slots": []},
            subject="Partial",
        )
        # Make sure the first message really was created before the failure
        assert OutgoingMessage.objects.count() == 1
        raise KeyError("failure on a later message")

    monkeypatch.setattr(emails, "facilitator_signups", fail_after_first)
    jobs.tick_emails(SimpleNamespace(is_stopping=False))

    assert not OutgoingMessage.objects.exists()
    data.cfg.refresh_from_db()
    assert data.cfg.last_sent is None
