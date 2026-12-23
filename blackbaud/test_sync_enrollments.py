"""Tests for syncing enrollments"""

from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from blackbaud.models import (
    Class,
    Course,
    School,
    Student,
    StudentEnrollment,
    Teacher,
    TeacherEnrollment,
)
from blackbaud.sync import (
    Transform,
    _get_transform_student_enrollments,
    _get_transform_teacher_enrollments,
    _inner_sync,
)


@pytest.mark.django_db
@pytest.mark.parametrize("model", [StudentEnrollment, TeacherEnrollment])
def test_enrollments_are_only_saved_when_changed(model):
    school = School.objects.create(sis_id="school", name="School", active=True)
    course = Course.objects.create(sis_id="course", title="Math", active=True)
    section = Class.objects.create(
        sis_id="class", title="Math 1", course=course, school=school, active=True
    )

    person: Any
    get_transform: Callable[..., Transform]

    if model is StudentEnrollment:
        person = Student.objects.create(sis_id="person", active=True)
        get_transform = _get_transform_student_enrollments
    else:
        person = Teacher.objects.create(sis_id="person", active=True)
        get_transform = _get_transform_teacher_enrollments

    transform = get_transform(
        {"person": person}, {"class": section}, {"school": school}
    )
    row = {
        "sourcedId": "enrollment",
        "status": "active",
        "user": {"sourcedId": "person"},
        "class": {"sourcedId": "class"},
        "school": {"sourcedId": "school"},
        "beginDate": "2026-09-01",
        "endDate": "2027-06-01",
    }

    def sync() -> list[str]:
        """Run the sync, and return the updates it made"""

        with CaptureQueriesContext(connection) as queries:
            _inner_sync(model, {"enrollment": row}, transform)

        return [q["sql"] for q in queries if q["sql"].startswith("UPDATE")]

    sync()
    assert sync() == []

    row["endDate"] = "2027-01-15"
    assert len(sync()) == 1
    assert model.objects.get().end_date == date(2027, 1, 15)
