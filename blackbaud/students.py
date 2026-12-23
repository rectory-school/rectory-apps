"""Calculations about students"""

from collections import defaultdict
from collections.abc import Iterable
from datetime import date

from blackbaud.models import (
    Class,
    Student,
    StudentEnrollment,
    Teacher,
    TeacherEnrollment,
)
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
    in_range = {"begin_date__lte": max(dates), "end_date__gte": min(dates)}

    student_enrollments: Iterable[StudentEnrollment] = StudentEnrollment.objects.filter(
        student__in=students, **in_range
    )
    students_by_id: dict[int, Student] = {obj.pk: obj for obj in students}

    relevant_class_ids: set[int] = {e.section_id for e in student_enrollments}

    relevant_classes: Iterable[Class] = Class.objects.filter(
        pk__in=relevant_class_ids,
        course__preferred_teacher_exclusion__isnull=True,
    )

    teacher_enrollments: Iterable[TeacherEnrollment] = TeacherEnrollment.objects.filter(
        section_id__in=relevant_class_ids, **in_range
    )
    teachers_by_id = Teacher.objects.in_bulk(
        {e.teacher_id for e in teacher_enrollments}
    )

    teacher_enrollments_by_section_id: defaultdict[int, set[TeacherEnrollment]] = (
        defaultdict(set)
    )
    student_enrollments_by_section_id: defaultdict[int, set[StudentEnrollment]] = (
        defaultdict(set)
    )

    for e_teacher in teacher_enrollments:
        teacher_enrollments_by_section_id[e_teacher.section_id].add(e_teacher)

    for e_student in student_enrollments:
        student_enrollments_by_section_id[e_student.section_id].add(e_student)

    # Pre-create the return dictionary so we are guaranteed
    # to have every student/date pair for return
    out: dict[tuple[Student, date], set[Teacher]] = {
        (s, d): set() for s in students for d in dates
    }

    for section in relevant_classes:
        section_id: int = section.pk
        s_e_objs = student_enrollments_by_section_id[section_id]
        t_e_objs = teacher_enrollments_by_section_id[section_id]

        for d in dates:
            for s_e in s_e_objs:
                student_id = s_e.student_id
                student = students_by_id[student_id]

                if s_e.begin_date <= d and d <= s_e.end_date:
                    for t_e in t_e_objs:
                        teacher_id = t_e.teacher_id
                        teacher = teachers_by_id[teacher_id]
                        if t_e.begin_date <= d and d <= t_e.end_date:
                            out[(student, d)].add(teacher)

    return out
