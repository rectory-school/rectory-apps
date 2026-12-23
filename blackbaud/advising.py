"""Advisory helper methods"""

from collections.abc import Iterable
from datetime import date
from typing import NamedTuple

from django.db.models import Prefetch, QuerySet
from django.utils import timezone

from accounts.models import User
from blackbaud.models import (
    Class,
    Course,
    School,
    Student,
    StudentEnrollment,
    Teacher,
    TeacherEnrollment,
)
from core.tracing import traced


class AdviseePair(NamedTuple):
    student: Student
    teacher: Teacher


def get_advisory_courses() -> QuerySet[Course]:
    return Course.objects.filter(
        advisory_course__isnull=False,
        active=True,
    )


def get_advisory_sections() -> QuerySet[Class]:
    courses = get_advisory_courses()

    return Class.objects.filter(
        course__in=courses,
        active=True,
    )


def get_advisory_schools() -> QuerySet[School]:
    return School.objects.filter(advisory_schools__isnull=False, active=True)


@traced
def get_advisees(
    limit_teachers: Iterable[Teacher] | None = None,
    limit_students: Iterable[Student] | None = None,
    as_of: date | None = None,
) -> set[AdviseePair]:
    """Get the advisee/advisor pairs for a given set of students and/or teachers"""

    if not as_of:
        as_of = timezone.now().date()

    # Enrollment history builds up over the years, so only load what is current
    current = {"begin_date__lte": as_of, "end_date__gte": as_of, "active": True}

    advisory_sections = get_advisory_sections().prefetch_related(
        Prefetch(
            "student_enrollments",
            queryset=StudentEnrollment.objects.filter(**current).select_related(
                "student"
            ),
        ),
        Prefetch(
            "teacher_enrollments",
            queryset=TeacherEnrollment.objects.filter(**current).select_related(
                "teacher"
            ),
        ),
    )
    school_students = Student.objects.filter(schools__in=get_advisory_schools())
    advisory_sections = advisory_sections.filter(students__in=school_students)

    # Only sections they are in now. Someone who has left a section must not get
    # the people who are still in it.
    if limit_teachers is not None:
        advisory_sections = advisory_sections.filter(
            teacher_enrollments__in=TeacherEnrollment.objects.filter(
                **current, teacher__in=limit_teachers
            )
        )

    if limit_students is not None:
        advisory_sections = advisory_sections.filter(
            student_enrollments__in=StudentEnrollment.objects.filter(
                **current, student__in=limit_students
            )
        )

    pairs: set[AdviseePair] = set()

    # The filters above join to students and teachers, which repeats sections
    for section in advisory_sections.distinct():
        for teacher_enrollment in section.teacher_enrollments.all():
            assert isinstance(teacher_enrollment, TeacherEnrollment)

            for student_enrollment in section.student_enrollments.all():
                assert isinstance(student_enrollment, StudentEnrollment)

                pairs.add(
                    AdviseePair(
                        teacher=teacher_enrollment.teacher,
                        student=student_enrollment.student,
                    )
                )

    return pairs


def is_advisor(user: User) -> bool:
    """Whether the teacher with this user's email currently has any advisees"""

    if not user.email:
        return False

    teachers = Teacher.objects.filter(email__iexact=user.email, active=True)
    return bool(get_advisees(teachers))


def get_advisees_by_advisors(
    limit_teachers: Iterable[Teacher] | None = None,
    limit_students: Iterable[Student] | None = None,
) -> dict[Teacher, set[Student]]:

    out: dict[Teacher, set[Student]] = {}

    for pair in get_advisees(limit_teachers, limit_students):
        if pair.teacher not in out:
            out[pair.teacher] = set()

        out[pair.teacher].add(pair.student)

    return out
