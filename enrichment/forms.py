from typing import Any

from django import forms
from django.db.models import Q
from django.utils import timezone

from accounts.models import User
from blackbaud.advising import get_advisees
from blackbaud.models import Student
from enrichment.bulk import slots_between
from enrichment.models import WEEKDAY_CHOICES, Option, Slot


class StudentsField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj: Student) -> str:
        return obj.display_name


class BulkAssignForm(forms.Form):
    option = forms.ModelChoiceField(queryset=Option.objects.none())
    students = StudentsField(queryset=Student.objects.none())
    start_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    end_date = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    weekdays = forms.TypedMultipleChoiceField(
        coerce=int,
        widget=forms.CheckboxSelectMultiple,
    )
    admin_lock = forms.BooleanField(required=False, label="Admin lock")
    replace = forms.BooleanField(
        required=False,
        initial=True,
        label="Replace existing assignments",
        help_text="Locked assignments are never replaced",
    )

    def __init__(self, *args: Any, user: User, **kwargs: Any):
        super().__init__(*args, **kwargs)

        today = timezone.localdate()

        options = (
            Option.objects.filter(Q(end_date__isnull=True) | Q(end_date__gte=today))
            .select_related("teacher")
            .order_by("teacher__family_name", "teacher__given_name", "pk")
        )
        if not user.has_perm("enrichment.use_admin_only_options"):
            options = options.filter(admin_only=False)

        option_field = self.fields["option"]
        assert isinstance(option_field, forms.ModelChoiceField)
        option_field.queryset = options

        advisee_ids = {pair.student.pk for pair in get_advisees()}
        students_field = self.fields["students"]
        assert isinstance(students_field, StudentsField)
        students_field.queryset = Student.objects.filter(pk__in=advisee_ids).order_by(
            "family_name", "nickname", "given_name"
        )

        # Only offer the days that enrichment currently runs on
        upcoming = Slot.objects.filter(date__gte=today).values_list("date", flat=True)
        weekdays = {day.weekday() for day in upcoming}
        weekdays_field = self.fields["weekdays"]
        assert isinstance(weekdays_field, forms.TypedMultipleChoiceField)
        weekdays_field.choices = [
            choice for choice in WEEKDAY_CHOICES if choice[0] in weekdays
        ]
        self.fields["weekdays"].initial = sorted(weekdays)
        self.fields["start_date"].initial = today

        if not user.has_perm("enrichment.set_admin_locked"):
            del self.fields["admin_lock"]

    def clean(self) -> dict[str, Any]:
        data = super().clean() or self.cleaned_data

        start, end = data.get("start_date"), data.get("end_date")
        if start and end and data.get("weekdays"):
            data["slots"] = slots_between(start, end, set(data["weekdays"]))
            if not data["slots"]:
                raise forms.ValidationError(
                    "There are no enrichment slots on those days in that date range"
                )

        return data
