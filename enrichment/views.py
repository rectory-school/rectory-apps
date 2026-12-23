import json
from collections import defaultdict
from datetime import date, timedelta
from functools import cached_property
from typing import Any

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.contrib.auth.models import AnonymousUser
from django.db.models import Q
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404
from django.template.defaultfilters import pluralize
from django.urls import reverse_lazy
from django.views import View
from django.views.decorators.http import require_http_methods
from django.views.generic import FormView, TemplateView
from pydantic import BaseModel, ValidationError, field_validator

import accounts.models
from accounts.models import User
from blackbaud.advising import get_advisees
from blackbaud.models import AdvisoryCourse, AdvisorySchool, Student, Teacher
from enrichment.bulk import BulkAssignment, Outcome
from enrichment.export import rosters_workbook
from enrichment.forms import BulkAssignForm
from enrichment.models import Option, Signup, Slot
from enrichment.slots import (
    GridGenerator,
    GridSignup,
    GridSlot,
    SlotID,
    StudentID,
)
from enrichment.weeks import current_week, get_monday, home_url, school_year, week_url


def _own_advisees(user: User) -> set[Student]:
    """The advisees of the teacher with this user's email"""

    teachers = Teacher.objects.filter(active=True, email__iexact=user.email)
    return {pair.student for pair in get_advisees(set(teachers))}


def _week_slots(base_date: date) -> list[Slot]:
    return sorted(
        Slot.objects.filter(
            date__gte=base_date, date__lt=(base_date + timedelta(days=7))
        ),
        key=lambda slot: slot.date,
    )


def _unassigned(user: User, slots: list[Slot], students: list[Student]) -> set[int]:
    """IDs of the students who still need to be assigned on any of the slots"""

    # A student whose option is no longer available still needs to be assigned
    grid = GridGenerator(user, slots, students)

    return {
        student.id
        for unassigned in grid.unassigned_by_slot.values()
        for student in unassigned
    }


class WeekMixin(View):
    """A page that shows the week in its URL, or the current week without one"""

    @property
    def selected_week(self) -> date | None:
        """The week in the URL, which links from this page need to keep"""

        return self.kwargs.get("week")

    @property
    def week_of(self) -> date:
        return self.selected_week or current_week()

    @cached_property
    def slots(self) -> list[Slot]:
        return _week_slots(self.week_of)

    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> Any:
        # One URL per week, however the date in it was come by
        if (week := self.selected_week) and week != get_monday(week):
            assert request.resolver_match
            url = week_url(
                request.resolver_match.view_name,
                get_monday(week),
                **{k: v for k, v in kwargs.items() if k != "week"},
            )
            query = request.META.get("QUERY_STRING")

            return HttpResponseRedirect(f"{url}?{query}" if query else url)

        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        context = {"selected_week": self.selected_week, "week_of": self.week_of}

        return {**context, **kwargs}


class AssignAllPermissionRequired(PermissionRequiredMixin):
    permission_required = ["enrichment.assign_all_advisees"]


class AnyPermissionRequiredMixin(PermissionRequiredMixin):
    """Require any one of the listed permissions, rather than all of them.

    Django's PermissionRequiredMixin requires every permission in
    `permission_required`; this only requires one of them.
    """

    request: HttpRequest

    def has_permission(self) -> bool:
        user = self.request.user

        return any(user.has_perm(perm) for perm in self.get_permission_required())


class AssignOtherAdviseePermissionRequired(AnyPermissionRequiredMixin):
    permission_required = (
        "enrichment.assign_all_advisees",
        "enrichment.assign_other_advisees",
    )


class Index(LoginRequiredMixin, WeekMixin, TemplateView):
    template_name = "enrichment/index.html"

    # Anyone with one of these has more on the menu than their own advisees
    menu_permissions = (
        "enrichment.assign_all_advisees",
        "enrichment.assign_other_advisees",
        "enrichment.view_reports",
    )

    @cached_property
    def own_advisees(self) -> set[Student]:
        user = self.request.user
        assert isinstance(user, User)
        return _own_advisees(user)

    @cached_property
    def has_menu_permission(self) -> bool:
        return any(self.request.user.has_perm(perm) for perm in self.menu_permissions)

    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        # A menu with only one link on it isn't worth stopping at, unless they
        # asked for it, which is how they get to change the week
        if (
            "menu" not in request.GET
            and not self.has_menu_permission
            and self.own_advisees
        ):
            url = week_url("enrichment:assign", self.selected_week)
            return HttpResponseRedirect(url)

        return super().get(request, *args, **kwargs)

    def get_counts(self) -> dict[str, Any]:
        """Unassigned students in the week, for the parts of the menu this user sees"""

        user = self.request.user
        assert isinstance(user, User)

        # None where there's nothing scheduled to be unassigned from
        counts: dict[str, Any] = {
            "own_unassigned_count": None,
            "unassigned_count": None,
        }

        if not (slots := self.slots):
            return counts

        if self.own_advisees:
            students = list(self.own_advisees)
            counts["own_unassigned_count"] = len(_unassigned(user, slots, students))

        if user.has_perm("enrichment.assign_all_advisees"):
            students = list({p.student for p in get_advisees()})
            counts["unassigned_count"] = len(_unassigned(user, slots, students))

        return counts

    def get_week_picker(self) -> dict[str, Any]:
        """Links for choosing a week from here on.

        With ?past, the choice is the current school year instead, so that
        earlier weeks of it can be reached.
        """

        current = current_week()
        past = "past" in self.request.GET
        slot_dates = Slot.objects.values_list("date", flat=True).distinct()
        weeks = {get_monday(d) for d in slot_dates}

        if past:
            weeks = {w for w in weeks if school_year(w) == school_year(current)}
        else:
            weeks = {w for w in weeks if w >= current}

        choices = sorted(weeks | {current})

        def link(week: date) -> str:
            # The current week is left out of the URL, so the link doesn't go stale
            url = home_url(None if week == current else week)
            return f"{url}&past" if past else url

        # The week being shown needn't be one of the choices
        earlier = [w for w in choices if w < self.week_of]
        later = [w for w in choices if w > self.week_of]

        return {
            "previous_week_url": link(earlier[-1]) if earlier else None,
            "next_week_url": link(later[0]) if later else None,
            "current_week_url": None if self.week_of == current else link(current),
            "weeks": [(week, link(week)) for week in choices],
        }

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        active_advisory_courses = AdvisoryCourse.objects.filter(course__active=True)
        active_advisory_schools = AdvisorySchool.objects.filter(school__active=True)

        context = {
            "active_advisory_courses": active_advisory_courses.exists(),
            "active_advisory_schools": active_advisory_schools.exists(),
            "is_advisor": bool(self.own_advisees),
            "has_menu_permission": self.has_menu_permission,
            **self.get_counts(),
            **self.get_week_picker(),
            **kwargs,
        }

        return super().get_context_data(**context)


class AssignView(LoginRequiredMixin, WeekMixin, TemplateView):
    """Default assignment view, which is for the user's advisees"""

    template_name = "enrichment/grid_standard.html"

    def get_title(self) -> str:
        return "My Advisees"

    @property
    def user(self) -> accounts.models.User:
        user = self.request.user
        if user.is_anonymous:
            raise ValueError("How did I get an anonymous user")

        assert isinstance(user, accounts.models.User)
        return user

    @cached_property
    def students(self) -> list[Student]:
        return sorted(
            _own_advisees(self.user),
            key=lambda student: (
                student.family_name,
                student.nickname,
                student.given_name,
            ),
        )

    def get_generator(self) -> GridGenerator:
        return GridGenerator(self.user, self.slots, self.students)

    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        if not self.students:
            return HttpResponseRedirect(home_url(self.selected_week))

        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        context = super().get_context_data(**kwargs)
        context["grid"] = self.get_generator()
        context["title"] = self.get_title()

        return context


class AssignAllView(AssignAllPermissionRequired, AssignView):
    """Assign all advisees"""

    def get_title(self) -> str:
        return "All Advisees"

    @cached_property
    def students(self) -> list[Student]:
        all_students = {pair.student for pair in get_advisees()}
        return sorted(
            all_students,
            key=lambda obj: (obj.family_name, obj.nickname, obj.given_name),
        )


class AssignForAdvisorView(AssignOtherAdviseePermissionRequired, AssignView):
    """Assign the advisees for a specific advisor"""

    def get_title(self) -> str:
        return f"Advisees for {self.teacher.full_name}"

    @cached_property
    def teacher(self) -> Teacher:
        return get_object_or_404(Teacher, pk=self.kwargs["teacher_id"])

    @cached_property
    def students(self) -> list[Student]:
        students = sorted(
            {pair.student for pair in get_advisees([self.teacher])},
            key=lambda obj: (obj.family_name, obj.nickname, obj.given_name),
        )

        return students


class AssignUnassignedView(AssignAllView):
    """Assignment view for only unassigned advisees"""

    def get_title(self) -> str:
        return "Unassigned Advisees"

    @cached_property
    def students(self) -> list[Student]:
        students = super().students

        unassigned_ids = _unassigned(self.user, self.slots, students)

        return [obj for obj in students if obj.pk in unassigned_ids]


class BulkAssignView(AssignAllPermissionRequired, FormView):
    """Assign students to one option across many slots, after a preview"""

    template_name = "enrichment/bulk_assign.html"
    form_class = BulkAssignForm
    success_url = reverse_lazy("enrichment:assign-bulk")

    def get_form_kwargs(self) -> dict[str, Any]:
        return {**super().get_form_kwargs(), "user": self.request.user}

    def form_valid(self, form: BulkAssignForm) -> HttpResponse:
        data = form.cleaned_data
        assert isinstance(self.request.user, accounts.models.User)

        assignment = BulkAssignment(
            user=self.request.user,
            option=data["option"],
            students=list(data["students"]),
            slots=data["slots"],
            admin_lock=data.get("admin_lock", False),
            replace=data["replace"],
        )
        plan = assignment.plan()

        confirmed = self.request.POST.get("confirm")
        if confirmed is not None and confirmed == plan.fingerprint:
            assignment.apply(plan)
            count = len(plan.changes)
            messages.success(
                self.request,
                f"Saved {count} assignment{pluralize(count)} to {assignment.option}",
            )
            return super().form_valid(form)

        return self.render_to_response(
            self.get_context_data(
                form=form,
                plan=plan,
                option=assignment.option,
                outdated=confirmed is not None,
                skipped=[
                    (label, items)
                    for outcome, label in SKIP_LABELS.items()
                    if (items := plan.of(outcome))
                ],
            )
        )


SKIP_LABELS = {
    Outcome.UNCHANGED: "Already assigned to this option",
    Outcome.KEPT: "Keeping the existing assignment",
    Outcome.LOCKED: "The existing assignment is locked",
    Outcome.CLOSED: "The slot is locked out",
    Outcome.UNAVAILABLE: "The option is not available",
}


class AdviseeListView(AssignAllPermissionRequired, WeekMixin, TemplateView):
    template_name = "enrichment/advisee_list.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        context = super().get_context_data(**kwargs)

        advisees = sorted(
            {p.student for p in get_advisees()},
            key=lambda student: (
                student.family_name,
                student.nickname,
                student.given_name,
            ),
        )

        context["advisees"] = advisees
        return context


class AdvisorListView(AssignOtherAdviseePermissionRequired, WeekMixin, TemplateView):
    template_name = "enrichment/advisor_list.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        context = super().get_context_data(**kwargs)

        advisors = sorted(
            {p.teacher for p in get_advisees()},
            key=lambda teacher: (
                teacher.family_name,
                teacher.given_name,
            ),
        )

        context["advisors"] = advisors
        return context


class AssignByStudentView(AssignAllView):
    """Assignment view for only a single student"""

    template_name = "enrichment/grid_flipped.html"

    def get_title(self) -> str:
        return self.student.display_name

    @cached_property
    def student(self) -> Student:
        return get_object_or_404(Student, pk=self.kwargs["student_id"])

    @cached_property
    def students(self) -> list[Student]:
        return [self.student]

    @cached_property
    def slots(self) -> list[Slot]:
        date_from = self.week_of
        date_to = date_from + timedelta(days=180)

        date_q = Q(date__gte=date_from, date__lte=date_to)

        slots = Slot.objects.filter(date_q).order_by("date")
        return list(slots)


class ReportView(PermissionRequiredMixin, WeekMixin, TemplateView):
    """A report on where the advisees are going over one week"""

    permission_required = "enrichment.view_reports"

    def get_generator(self) -> GridGenerator:
        students = {pair.student for pair in get_advisees()}
        sorted_students = sorted(students, key=lambda obj: obj.sort_key)
        assert isinstance(self.request.user, accounts.models.User)

        return GridGenerator(self.request.user, self.slots, sorted_students)


class StudentDestinationsView(ReportView):
    """Where each student is going"""

    template_name = "enrichment/student_destinations.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        grid = self.get_generator()

        badly_assigned: defaultdict[GridSlot, list[GridSignup]] = defaultdict(list)
        for signup in sorted(
            grid.invalid_signups, key=lambda obj: obj.student.sort_key
        ):
            badly_assigned[signup.slot].append(signup)

        context = {
            "by_student": [(row.slot, row.students) for row in grid.pivoted_rows],
            "badly_assigned": [
                (slot, badly_assigned[slot])
                for slot in grid.slots
                if slot in badly_assigned
            ],
        }

        return super().get_context_data(**context, **kwargs)


class LocationRostersView(ReportView):
    """Who is going to each location"""

    template_name = "enrichment/location_rosters.html"

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        grid = self.get_generator()

        by_option = [
            (slot, grid.roster[slot], grid.unassigned_by_slot[slot])
            for slot in grid.slots
        ]

        return super().get_context_data(by_option=by_option, **kwargs)


class LocationRostersExportView(ReportView):
    """The location rosters as a spreadsheet"""

    def get(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        filename = f"rosters-{self.week_of.isoformat()}.xlsx"

        return HttpResponse(
            rosters_workbook(self.get_generator()),
            content_type=(
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ),
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )


class AssignInput(BaseModel):
    slot_id: int
    student_id: int
    option_id: int | None = None
    admin_lock: bool = False

    # Todo: These validators are inefficient, they should use some sort
    # of computed property. Right now the table gets queried twice

    @field_validator("slot_id")
    @classmethod
    def slot_must_exist(cls, v: int) -> int:
        if not Slot.objects.filter(pk=v).exists():
            raise ValueError("Slot does not exist")

        return v

    @field_validator("student_id")
    @classmethod
    def student_must_exist(cls, v: int) -> int:
        if not Student.objects.filter(pk=v).exists():
            raise ValueError("Student does not exist")

        return v

    @field_validator("option_id")
    @classmethod
    def option_must_exist(cls, v: int | None) -> int | None:
        if not v:
            return v

        if not Option.objects.filter(pk=v).exists():
            raise ValueError("Option does not exist")

        return v

    def get_student(self) -> Student:
        return Student.objects.get(pk=self.student_id)

    def get_slot(self) -> Slot:
        return Slot.objects.get(pk=self.slot_id)

    def get_option(self) -> Option | None:
        if not self.option_id:
            return None

        return Option.objects.get(pk=self.option_id)


@require_http_methods(["POST"])
def assign(request: HttpRequest) -> JsonResponse:
    # The grid's script reads the response, so it can't follow a login redirect
    if not request.user.is_authenticated:
        return JsonResponse({"success": False, "code": "not-logged-in"}, status=401)

    try:
        json_data = json.loads(request.body)
        data = AssignInput(**json_data)
    except ValidationError as exc:
        return JsonResponse(
            {
                "success": False,
                "code": "validation-failed",
                # Pydantic's errors() embeds the original exception object in
                # "ctx", which isn't JSON serializable. Going through json()
                # gets us the same errors in a serializable form.
                "errors": json.loads(exc.json()),
            }
        )
    except json.JSONDecodeError:
        return JsonResponse(
            {
                "success": False,
                "code": "json-parse-failed",
            }
        )

    student = data.get_student()
    slot = data.get_slot()
    option = data.get_option()

    if not _user_can_assign_student(request.user, student):
        return JsonResponse(
            {
                "success": False,
                "code": "advisor-authentication-failed",
            }
        )

    assert isinstance(request.user, accounts.models.User)
    generator = GridGenerator(request.user, [slot], [student])

    grid_slot = generator.slots_by_id[SlotID(data.slot_id)]
    grid_student = generator.students_by_id[StudentID(data.student_id)]

    config = generator.grid_row_slots[(grid_student, grid_slot)]

    if not config.editable:
        return JsonResponse(
            {
                "success": False,
                "code": "slot-not-editable",
            }
        )

    if not option:
        Signup.objects.filter(slot=slot, student=student).delete()
        return JsonResponse({"success": True})

    all_options = config.preferred_options + config.remaining_options
    all_option_ids = [int(obj.id) for obj in all_options]

    if option.pk not in all_option_ids:
        return JsonResponse(
            {
                "success": False,
                "code": "option-not-applicable",
            }
        )

    # Edge case: Make sure nobody sends the admin locked flag on a slot
    # they could edit, but can't set the admin lock for
    if data.admin_lock and not generator._can_set_admin_locked:
        return JsonResponse(
            {
                "success": False,
                "code": "no-admin-lock-permission",
            }
        )

    try:
        signup = Signup.objects.get(slot=slot, student=student)
    except Signup.DoesNotExist:
        signup = Signup(slot=slot, student=student)

    signup.admin_locked = data.admin_lock
    signup.option = option
    signup.save()

    return JsonResponse({"success": True})


def _user_can_assign_student(user: User | AnonymousUser, student: Student) -> bool:
    """Check if a user can assign a given student"""

    assign_any_perms = (
        "enrichment.assign_all_advisees",
        "enrichment.assign_other_advisees",
    )

    for perm in assign_any_perms:
        if user.has_perm(perm):
            return True

    if user.is_anonymous:
        return False

    if not user.email:
        return False

    teachers = Teacher.objects.filter(email__iexact=user.email)

    pairs = get_advisees(teachers, [student])

    for teacher in teachers:
        if (student, teacher) in pairs:
            return True

    return False
