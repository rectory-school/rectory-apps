from datetime import date, timedelta
from uuid import uuid4

import pytest

import blackbaud.models
from blackbaud import advising


@pytest.mark.django_db
def test_get_advisees():
    middle_school = blackbaud.models.School(
        sis_id=uuid4().hex,
        active=True,
        name="Middle School",
    )
    middle_school.save()

    course = blackbaud.models.Course(
        sis_id=uuid4().hex,
        active=True,
        title="Advisory",
    )
    course.save()

    student = blackbaud.models.Student(
        sis_id=uuid4().hex,
        active=True,
        given_name="Jimmy",
        family_name="Neutron",
        email="example@example.org",
    )
    student.save()

    teacher = blackbaud.models.Teacher(
        sis_id=uuid4().hex,
        active=True,
        given_name="Adam",
        family_name="Peacock",
        email="example@example.org",
    )
    teacher.save()

    section = blackbaud.models.Class(
        sis_id=uuid4().hex,
        active=True,
        title="Peacock advising",
        course=course,
        school=middle_school,
    )
    section.save()

    blackbaud.models.TeacherEnrollment.objects.create(
        sis_id=uuid4().hex,
        active=True,
        section=section,
        teacher=teacher,
        school=middle_school,
        begin_date=date.today() - timedelta(days=30),
        end_date=date.today() + timedelta(days=30),
    )

    blackbaud.models.StudentEnrollment.objects.create(
        sis_id=uuid4().hex,
        active=True,
        section=section,
        student=student,
        school=middle_school,
        begin_date=date.today() - timedelta(days=30),
        end_date=date.today() + timedelta(days=30),
    )

    blackbaud.models.AdvisoryCourse.objects.create(course=course)

    assert list(advising.get_advisory_courses()) == [course]


@pytest.mark.django_db
def test_get_advisory_courses():
    course = blackbaud.models.Course(
        sis_id=uuid4().hex,
        active=True,
        title="Advisory",
    )
    course.save()

    blackbaud.models.AdvisoryCourse.objects.create(course=course)

    assert list(advising.get_advisory_courses()) == [course]


@pytest.mark.django_db
def test_only_current_enrollments_make_advisees():
    as_of = date(2022, 3, 1)
    day = timedelta(days=1)
    school = blackbaud.models.School.objects.create(
        sis_id=uuid4().hex, active=True, name="Middle School"
    )
    course = blackbaud.models.Course.objects.create(
        sis_id=uuid4().hex, active=True, title="Advisory"
    )
    section = blackbaud.models.Class.objects.create(
        sis_id=uuid4().hex, active=True, course=course, school=school
    )
    blackbaud.models.AdvisoryCourse.objects.create(course=course)
    blackbaud.models.AdvisorySchool.objects.create(school=school)

    def enroll(begin, end, active=True):
        """A student and a teacher in the section, over the same dates"""

        student = blackbaud.models.Student.objects.create(
            sis_id=uuid4().hex, active=True
        )
        student.schools.add(school)
        teacher = blackbaud.models.Teacher.objects.create(
            sis_id=uuid4().hex, active=True
        )
        common = {
            "sis_id": uuid4().hex,
            "section": section,
            "school": school,
            "begin_date": begin,
            "end_date": end,
            "active": active,
        }
        blackbaud.models.StudentEnrollment.objects.create(student=student, **common)
        blackbaud.models.TeacherEnrollment.objects.create(teacher=teacher, **common)
        return student, teacher

    ends_today = enroll(as_of - 30 * day, as_of)
    starts_today = enroll(as_of, as_of + 30 * day)
    enroll(as_of - 30 * day, as_of - day)
    enroll(as_of + day, as_of + 30 * day)
    enroll(as_of - 30 * day, as_of + 30 * day, active=False)

    current = [ends_today, starts_today]

    assert advising.get_advisees(as_of=as_of) == {
        advising.AdviseePair(student=student, teacher=teacher)
        for student, _ in current
        for _, teacher in current
    }


@pytest.mark.django_db
@pytest.mark.parametrize("left_by", ["ended", "inactive"])
def test_limits_ignore_people_who_left_the_section(left_by):
    as_of = date(2022, 3, 1)
    day = timedelta(days=1)
    school = blackbaud.models.School.objects.create(
        sis_id=uuid4().hex, active=True, name="Middle School"
    )
    course = blackbaud.models.Course.objects.create(
        sis_id=uuid4().hex, active=True, title="Advisory"
    )
    section = blackbaud.models.Class.objects.create(
        sis_id=uuid4().hex, active=True, course=course, school=school
    )
    blackbaud.models.AdvisoryCourse.objects.create(course=course)
    blackbaud.models.AdvisorySchool.objects.create(school=school)

    current = {"end_date": as_of + 30 * day, "active": True}
    left = {
        "ended": {"end_date": as_of - day, "active": True},
        "inactive": {"end_date": as_of + 30 * day, "active": False},
    }[left_by]

    def add_student(enrollment):
        student = blackbaud.models.Student.objects.create(
            sis_id=uuid4().hex, active=True
        )
        student.schools.add(school)
        blackbaud.models.StudentEnrollment.objects.create(
            sis_id=uuid4().hex,
            section=section,
            school=school,
            student=student,
            begin_date=as_of - 30 * day,
            **enrollment,
        )
        return student

    def add_teacher(enrollment):
        teacher = blackbaud.models.Teacher.objects.create(
            sis_id=uuid4().hex, active=True
        )
        blackbaud.models.TeacherEnrollment.objects.create(
            sis_id=uuid4().hex,
            section=section,
            school=school,
            teacher=teacher,
            begin_date=as_of - 30 * day,
            **enrollment,
        )
        return teacher

    student, old_student = add_student(current), add_student(left)
    teacher, old_teacher = add_teacher(current), add_teacher(left)
    pairs = {advising.AdviseePair(student=student, teacher=teacher)}

    assert advising.get_advisees([teacher], as_of=as_of) == pairs
    assert advising.get_advisees([old_teacher], as_of=as_of) == set()
    assert advising.get_advisees(limit_students=[student], as_of=as_of) == pairs
    assert advising.get_advisees(limit_students=[old_student], as_of=as_of) == set()
