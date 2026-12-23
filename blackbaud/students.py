"""Calculations about students"""

from collections.abc import Iterable
from datetime import date

from blackbaud.models import Student, StudentEnrollment, Teacher
from core.tracing import traced


@traced
def teachers_for_students(
    students: Iterable[Student], dates: set[date]
) -> dict[tuple[Student, date], set[Teacher]]:
    """Get the teachers that a relevant to a collection
    of students for a set of given dates"""

    if not dates:
        return {}

    # Enrollment history builds up over the years, so only load what can apply to
    # one of the dates. The exact dates are checked below.
    low, high = min(dates), max(dates)
    students_by_id: dict[int, Student] = {obj.pk: obj for obj in students}

    # A row for each pairing of a student's enrollment with a teacher's in the same
    # section. Plain tuples and IDs, as this is thousands of rows on every
    # assignment page.
    rows = StudentEnrollment.objects.filter(
        student__in=students_by_id.keys(),
        active=True,
        begin_date__lte=high,
        end_date__gte=low,
        section__course__preferred_teacher_exclusion__isnull=True,
        section__teacher_enrollments__active=True,
        section__teacher_enrollments__begin_date__lte=high,
        section__teacher_enrollments__end_date__gte=low,
    ).values_list(
        "student_id",
        "begin_date",
        "end_date",
        "section__teacher_enrollments__teacher_id",
        "section__teacher_enrollments__begin_date",
        "section__teacher_enrollments__end_date",
    )

    # Every student and date gets an entry, even without any teachers
    teacher_ids: dict[tuple[int, date], set[int]] = {
        (student_id, d): set() for student_id in students_by_id for d in dates
    }

    for student_id, s_begin, s_end, teacher_id, t_begin, t_end in rows:
        for d in dates:
            if s_begin <= d <= s_end and t_begin <= d <= t_end:
                teacher_ids[(student_id, d)].add(teacher_id)

    teachers_by_id = Teacher.objects.in_bulk(set().union(*teacher_ids.values()))

    return {
        (students_by_id[student_id], d): {teachers_by_id[pk] for pk in pks}
        for (student_id, d), pks in teacher_ids.items()
    }
