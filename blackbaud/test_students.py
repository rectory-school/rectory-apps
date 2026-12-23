from datetime import date
from uuid import uuid4

import pytest

from blackbaud.models import (
    Class,
    Course,
    PreferredTeacherExclusion,
    School,
    Student,
    StudentEnrollment,
    Teacher,
    TeacherEnrollment,
)
from blackbaud.students import teachers_for_students


@pytest.mark.django_db
def test_basic_student_teacher():
    middle_school = School()
    middle_school.name = "Middle school"
    middle_school.active = True
    middle_school.save()

    student = Student()
    student.sis_id = uuid4().hex
    student.active = True

    student.given_name = "Student"
    student.family_name = "1"
    student.email = "student1@example.org"
    student.grade = "9th grade"

    student.save()
    student.schools.add(middle_school)

    algebra = Course()
    algebra.sis_id = uuid4().hex
    algebra.active = True
    algebra.title = "Algebra"
    algebra.save()

    algebra_class = Class()
    algebra_class.sis_id = uuid4().hex
    algebra_class.active = True
    algebra_class.title = "Algebra ALG-123"
    algebra_class.course = algebra
    algebra_class.school = middle_school
    algebra_class.save()

    teacher = Teacher()
    teacher.sis_id = uuid4().hex
    teacher.active = True
    teacher.given_name = "Adam"
    teacher.family_name = "Peacock"
    teacher.email = "mr_peacock@example.org"
    teacher.save()
    teacher.schools.add(middle_school)

    jan_1 = date(2022, 1, 1)
    march_1 = date(2022, 3, 1)
    april_1 = date(2022, 5, 1)
    june_1 = date(2022, 6, 1)

    teacher_enrollment = TeacherEnrollment()
    teacher_enrollment.sis_id = uuid4().hex
    teacher_enrollment.active = True
    teacher_enrollment.teacher = teacher
    teacher_enrollment.section = algebra_class
    teacher_enrollment.teacher = teacher
    teacher_enrollment.school = middle_school
    teacher_enrollment.begin_date = jan_1
    teacher_enrollment.end_date = june_1
    teacher_enrollment.save()

    student_enrollment = StudentEnrollment()
    student_enrollment.sis_id = uuid4().hex
    student_enrollment.active = True
    student_enrollment.student = student
    student_enrollment.section = algebra_class
    student_enrollment.school = middle_school
    student_enrollment.begin_date = jan_1
    student_enrollment.end_date = june_1
    student_enrollment.save()

    actual = teachers_for_students([student], {march_1, april_1})
    expected = {(student, march_1): {teacher}, (student, april_1): {teacher}}

    assert actual == expected


@pytest.mark.django_db
def test_teacher_removed_on_date():
    middle_school = School()
    middle_school.name = "Middle school"
    middle_school.active = True
    middle_school.save()

    student = Student()
    student.sis_id = uuid4().hex
    student.active = True

    student.given_name = "Student"
    student.family_name = "1"
    student.email = "student1@example.org"
    student.grade = "9th grade"

    student.save()
    student.schools.add(middle_school)

    algebra = Course()
    algebra.sis_id = uuid4().hex
    algebra.active = True
    algebra.title = "Algebra"
    algebra.save()

    algebra_class = Class()
    algebra_class.sis_id = uuid4().hex
    algebra_class.active = True
    algebra_class.title = "Algebra ALG-123"
    algebra_class.course = algebra
    algebra_class.school = middle_school
    algebra_class.save()

    adam = Teacher()
    adam.sis_id = uuid4().hex
    adam.active = True
    adam.given_name = "Adam"
    adam.family_name = "Peacock"
    adam.email = "mr_peacock@example.org"
    adam.save()
    adam.schools.add(middle_school)

    lisa = Teacher()
    lisa.sis_id = uuid4().hex
    lisa.active = True
    lisa.given_name = "Lisa"
    lisa.family_name = "Hart"
    lisa.email = "mrs_hart@example.org"
    lisa.save()
    lisa.schools.add(middle_school)

    jan_1 = date(2022, 1, 1)
    march_1 = date(2022, 3, 1)
    april_1 = date(2022, 5, 1)
    june_1 = date(2022, 6, 1)

    adam_enrollment = TeacherEnrollment()
    adam_enrollment.sis_id = uuid4().hex
    adam_enrollment.active = True
    adam_enrollment.teacher = adam
    adam_enrollment.section = algebra_class
    adam_enrollment.school = middle_school
    adam_enrollment.begin_date = jan_1
    adam_enrollment.end_date = june_1
    adam_enrollment.save()

    lisa_enrollment = TeacherEnrollment()
    lisa_enrollment.sis_id = uuid4().hex
    lisa_enrollment.active = True
    lisa_enrollment.teacher = lisa
    lisa_enrollment.section = algebra_class
    lisa_enrollment.school = middle_school
    lisa_enrollment.begin_date = jan_1
    lisa_enrollment.end_date = march_1
    lisa_enrollment.save()

    student_enrollment = StudentEnrollment()
    student_enrollment.sis_id = uuid4().hex
    student_enrollment.active = True
    student_enrollment.student = student
    student_enrollment.section = algebra_class
    student_enrollment.school = middle_school
    student_enrollment.begin_date = jan_1
    student_enrollment.end_date = june_1
    student_enrollment.save()

    actual = teachers_for_students([student], {march_1, april_1})

    # Adam was teaching from Jan 1 to June 1. Lisa was teaching from Jan 1 to March 1
    expected = {(student, march_1): {adam, lisa}, (student, april_1): {adam}}

    assert actual == expected


@pytest.mark.django_db
def test_excluded_course():
    school = School.objects.create(sis_id=uuid4().hex, name="School", active=True)
    student = Student.objects.create(sis_id=uuid4().hex, active=True)
    day = date(2022, 3, 1)
    dates = {"begin_date": date(2022, 1, 1), "end_date": date(2022, 6, 1)}

    def enroll(title: str, *teachers: Teacher) -> Course:
        course = Course.objects.create(sis_id=uuid4().hex, title=title, active=True)
        section = Class.objects.create(
            sis_id=uuid4().hex,
            title=title,
            course=course,
            school=school,
            active=True,
        )
        StudentEnrollment.objects.create(
            sis_id=uuid4().hex,
            student=student,
            section=section,
            active=True,
            school=school,
            **dates,
        )
        for teacher in teachers:
            TeacherEnrollment.objects.create(
                sis_id=uuid4().hex,
                teacher=teacher,
                section=section,
                active=True,
                school=school,
                **dates,
            )
        return course

    both = Teacher.objects.create(sis_id=uuid4().hex, active=True)
    excluded_only = Teacher.objects.create(sis_id=uuid4().hex, active=True)

    enroll("Algebra", both)
    project_read = enroll("Project Read", both, excluded_only)

    assert teachers_for_students([student], {day}) == {
        (student, day): {both, excluded_only}
    }

    PreferredTeacherExclusion.objects.create(course=project_read)

    assert teachers_for_students([student], {day}) == {(student, day): {both}}


@pytest.mark.django_db
def test_enrollment_date_boundaries():
    school = School.objects.create(sis_id=uuid4().hex, name="School", active=True)
    course = Course.objects.create(sis_id=uuid4().hex, title="Math", active=True)
    student = Student.objects.create(sis_id=uuid4().hex, active=True)
    first, last = date(2022, 3, 1), date(2022, 3, 31)

    def enroll(begin: date, end: date) -> Teacher:
        """A section of its own, with the student and a teacher enrolled"""

        section = Class.objects.create(
            sis_id=uuid4().hex, course=course, school=school, active=True
        )
        teacher = Teacher.objects.create(sis_id=uuid4().hex, active=True)
        common = {
            "section": section,
            "school": school,
            "begin_date": begin,
            "end_date": end,
            "active": True,
        }
        StudentEnrollment.objects.create(sis_id=uuid4().hex, student=student, **common)
        TeacherEnrollment.objects.create(sis_id=uuid4().hex, teacher=teacher, **common)
        return teacher

    enroll(date(2021, 9, 1), date(2022, 2, 28))
    ends_on_first = enroll(date(2021, 9, 1), first)
    starts_on_last = enroll(last, date(2022, 6, 1))
    enroll(date(2022, 4, 1), date(2022, 6, 1))
    # Within the range of the dates, but not on either of them
    enroll(date(2022, 3, 10), date(2022, 3, 20))

    assert teachers_for_students([student], {first, last}) == {
        (student, first): {ends_on_first},
        (student, last): {starts_on_last},
    }


@pytest.mark.django_db
def test_no_dates():
    student = Student.objects.create(sis_id=uuid4().hex, active=True)

    assert teachers_for_students([student], set()) == {}


@pytest.mark.django_db
def test_student_and_teacher_have_to_overlap():
    school = School.objects.create(sis_id=uuid4().hex, name="School", active=True)
    course = Course.objects.create(sis_id=uuid4().hex, title="Math", active=True)
    section = Class.objects.create(
        sis_id=uuid4().hex, course=course, school=school, active=True
    )
    student = Student.objects.create(sis_id=uuid4().hex, active=True)
    teacher = Teacher.objects.create(sis_id=uuid4().hex, active=True)
    first, last = date(2022, 3, 1), date(2022, 3, 31)
    common = {"section": section, "school": school, "active": True}

    # Both are in the section within the range of the dates, but never together
    StudentEnrollment.objects.create(
        sis_id=uuid4().hex,
        student=student,
        begin_date=first,
        end_date=first,
        **common,
    )
    TeacherEnrollment.objects.create(
        sis_id=uuid4().hex,
        teacher=teacher,
        begin_date=last,
        end_date=last,
        **common,
    )

    assert teachers_for_students([student], {first, last}) == {
        (student, first): set(),
        (student, last): set(),
    }


@pytest.mark.django_db
def test_inactive_enrollments_are_ignored():
    """An enrollment that has gone from the SIS keeps its original end date"""

    school = School.objects.create(sis_id=uuid4().hex, name="School", active=True)
    course = Course.objects.create(sis_id=uuid4().hex, title="Math", active=True)
    student = Student.objects.create(sis_id=uuid4().hex, active=True)
    day = date(2022, 3, 1)

    def enroll(student_active: bool, teacher_active: bool) -> Teacher:
        section = Class.objects.create(
            sis_id=uuid4().hex, course=course, school=school, active=True
        )
        teacher = Teacher.objects.create(sis_id=uuid4().hex, active=True)
        common = {
            "section": section,
            "school": school,
            "begin_date": date(2022, 1, 1),
            "end_date": date(2022, 6, 1),
        }
        StudentEnrollment.objects.create(
            sis_id=uuid4().hex, student=student, active=student_active, **common
        )
        TeacherEnrollment.objects.create(
            sis_id=uuid4().hex, teacher=teacher, active=teacher_active, **common
        )
        return teacher

    current = enroll(student_active=True, teacher_active=True)
    enroll(student_active=False, teacher_active=True)
    enroll(student_active=True, teacher_active=False)

    assert teachers_for_students([student], {day}) == {(student, day): {current}}
