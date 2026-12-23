from collections import Counter
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Any
from urllib.parse import urlencode

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.widgets import AdminSplitDateTime
from django.db.models import Count, Q, QuerySet
from django.http import HttpRequest
from django.template.defaultfilters import pluralize
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _
from django_stubs_ext import StrOrPromise

from enrichment import models
from enrichment.slots import get_upcoming_invalid_signups
from enrichment.views import get_monday


class DateFilter(admin.SimpleListFilter):
    title = _("date")
    parameter_name = "date"

    def lookups(
        self, request: HttpRequest, model_admin: admin.ModelAdmin
    ) -> Iterable[tuple[str, StrOrPromise]]:
        return (
            ("future", _("Future")),
            ("past", _("Past")),
        )

    def queryset(
        self, request: HttpRequest, queryset: QuerySet[models.Slot]
    ) -> QuerySet[models.Slot]:
        if self.value() == "future":
            return queryset.filter(date__gte=date.today())

        if self.value() == "past":
            return queryset.filter(date__lt=date.today())

        return queryset


class SlotForm(forms.ModelForm[models.Slot]):
    editable_until = forms.SplitDateTimeField(
        required=False, widget=AdminSplitDateTime()
    )

    class Meta:
        model = models.Slot
        fields = "__all__"  # noqa: DJ007


@admin.register(models.Slot)
class SlotAdmin(admin.ModelAdmin[models.Slot]):
    """Admin for slots"""

    list_filter = [DateFilter]
    form = SlotForm
    list_display = ["__str__", "date", "weekday", "editable_until"]
    actions = ["reset_edit_time"]

    def save_model(
        self,
        request: HttpRequest,
        obj: models.Slot,
        form: forms.ModelForm,
        change: bool,
    ) -> None:
        if not obj.editable_until:
            obj.editable_until = default_editable_until(
                obj.date,
                timezone.get_current_timezone(),
            )
        return super().save_model(request, obj, form, change)

    @admin.action(description="Reset edit time", permissions=["change"])
    def reset_edit_time(
        self, request: HttpRequest, queryset: QuerySet[models.Slot]
    ) -> None:
        for slot in queryset:
            slot.editable_until = default_editable_until(
                slot.date, timezone.get_current_timezone()
            )
            slot.save()

    @admin.display(description="Weekday")
    def weekday(self, obj: models.Slot) -> str:
        return obj.date.strftime("%A")


class OptionAvailableFilter(admin.SimpleListFilter):
    title = _("available")
    parameter_name = "available"

    def lookups(
        self, request: HttpRequest, model_admin: admin.ModelAdmin
    ) -> Iterable[tuple[str, StrOrPromise]]:
        return (
            ("yes", _("Current available")),
            ("no", _("Not currently available")),
        )

    def queryset(
        self, request: HttpRequest, queryset: QuerySet[models.Option]
    ) -> QuerySet[models.Option]:
        today = date.today()

        available_query = Q(start_date__lte=today) & (
            Q(end_date__isnull=True) | Q(end_date__gte=today)
        )

        if self.value() == "yes":
            return queryset.filter(available_query)

        if self.value() == "no":
            return queryset.filter(~available_query)

        return queryset


@admin.register(models.Option)
class OptionAdmin(admin.ModelAdmin[models.Option]):
    """Admin for slot options"""

    list_display = ["__str__", "disp_signup_count"]
    actions = ["disable_today", "remove_end_date"]
    list_filter = [OptionAvailableFilter, "end_date"]
    save_on_top = True
    autocomplete_fields = ("teacher",)
    filter_horizontal = (
        "only_available_on",
        "not_available_on",
    )

    fieldsets = (
        (
            None,
            {
                "fields": (
                    "teacher",
                    "location",
                    "description",
                    "start_date",
                    "end_date",
                )
            },
        ),
        (
            "Limits",
            {
                "fields": (
                    "admin_only",
                    "suppress_emails",
                    "only_available_on",
                    "not_available_on",
                ),
            },
        ),
    )

    def get_queryset(self, request: HttpRequest) -> QuerySet[models.Option]:
        qs = super().get_queryset(request).select_related("teacher")
        qs = qs.annotate(signup_count=Count("signup"))

        return qs

    def save_related(
        self,
        request: HttpRequest,
        form: forms.ModelForm,
        formsets: Any,
        change: bool,
    ) -> None:
        # The slots are many to many, so they aren't saved until this point
        super().save_related(request, form, formsets, change)
        self._warn_unavailable_signups(request, [form.instance])

    def _warn_unavailable_signups(
        self, request: HttpRequest, options: Iterable[models.Option]
    ) -> None:
        """Warn if students are signed up for options when they aren't available"""

        signups = get_upcoming_invalid_signups(options)
        can_assign = request.user.has_perm("enrichment.assign_all_advisees")

        for option in options:
            counts = Counter(
                signup.slot for signup in signups if signup.option.id == option.pk
            )
            if not counts:
                continue

            lines = []
            for slot, count in sorted(counts.items()):
                label = f"{date_format(slot.date)}: {count} student{pluralize(count)}"
                if can_assign:
                    url = reverse("enrichment:assign-unassigned")
                    query = urlencode({"date": get_monday(slot.date).isoformat()})
                    label = format_html('<a href="{}?{}">{}</a>', url, query, label)

                lines.append((label,))

            self.message_user(
                request,
                format_html(
                    "Students are signed up for {} when it is not available. "
                    "They are now considered unassigned, and need to be assigned "
                    "to another option:<br>{}",
                    option,
                    format_html_join(mark_safe("<br>"), "{}", lines),
                ),
                messages.WARNING,
            )

    @admin.action(description=_("Set end date to today"), permissions=["change"])
    def disable_today(
        self, request: HttpRequest, queryset: QuerySet[models.Option]
    ) -> None:
        # The queryset may be filtered by the end date, so it
        # can't be relied on to have the same options after the update
        options = list(queryset)
        queryset.update(end_date=date.today())
        self._warn_unavailable_signups(request, options)

    @admin.action(description=_("Remove end date"), permissions=["change"])
    def remove_end_date(
        self, request: HttpRequest, queryset: QuerySet[models.Option]
    ) -> None:
        queryset.update(end_date=None)

    def has_delete_permission(
        self, request: HttpRequest, obj: models.Option | None = None
    ) -> bool:
        # signup_count is added to the queryset in the admin model
        if obj and getattr(obj, "signup_count") > 0:
            return False

        return super().has_delete_permission(request, obj)

    @admin.decorators.display(description="All time signups", ordering="signup_count")
    def disp_signup_count(self, obj: models.Option) -> int:
        return getattr(obj, "signup_count")


class SignupDateFilter(admin.SimpleListFilter):
    title = _("date")
    parameter_name = "date"

    def lookups(
        self, request: HttpRequest, model_admin: admin.ModelAdmin
    ) -> Iterable[tuple[str, StrOrPromise]]:
        return (
            ("future", _("Future")),
            ("past", _("Past")),
        )

    def queryset(
        self, request: HttpRequest, queryset: QuerySet[models.Signup]
    ) -> QuerySet[models.Signup]:
        if self.value() == "future":
            return queryset.filter(slot__date__gte=date.today())

        if self.value() == "past":
            return queryset.filter(slot__date__lt=date.today())

        return queryset


@admin.register(models.Signup)
class SignupAdmin(admin.ModelAdmin[models.Signup]):
    """Signup admin"""

    list_filter = (SignupDateFilter, "option__teacher")
    search_fields = (
        "option__teacher__family_name",
        "option__teacher__given_name",
        "student__given_name",
        "student__family_name",
    )

    def get_queryset(self, request: HttpRequest) -> QuerySet[models.Signup]:
        return (
            super()
            .get_queryset(request)
            .select_related("slot", "student", "option", "option__teacher")
        )


@admin.register(models.EditConfig)
class EditConfigAdmin(admin.ModelAdmin[models.EditConfig]):
    """Config for editable config"""

    list_display = ["__str__", "days_before", "time"]


def default_editable_until(for_date: date, zone: tzinfo) -> datetime:
    weekday = for_date.weekday()

    # Default to midnight UTC the day before

    try:
        config: models.EditConfig = models.EditConfig.objects.get(weekday=weekday)
        out = datetime.combine(for_date, config.time)
        out += timedelta(days=config.days_before * -1)
        return out.replace(tzinfo=zone)

    except models.EditConfig.DoesNotExist:
        out = datetime.combine(for_date + timedelta(days=-1), time(23, 59, 59))
        return out.replace(tzinfo=zone)


class RelatedAddressInline(
    admin.TabularInline[models.RelatedAddress, models.EmailConfig]
):
    model = models.RelatedAddress


@admin.register(models.EmailConfig)
class EmailConfigAdmin(admin.ModelAdmin[models.EmailConfig]):
    """Email config admin"""

    inlines = [RelatedAddressInline]

    readonly_fields = ("last_sent", "next_run")

    fieldsets = (
        (
            None,
            {
                "fields": (
                    "report",
                    "start",
                    "end",
                    "enabled",
                    "last_sent",
                    "next_run",
                )
            },
        ),
        (
            "From",
            {
                "fields": (
                    "from_name",
                    "from_address",
                ),
            },
        ),
        (
            "Scheduling",
            {
                "fields": (
                    "timezone",
                    "time",
                    "monday",
                    "tuesday",
                    "wednesday",
                    "thursday",
                    "friday",
                    "saturday",
                    "sunday",
                ),
            },
        ),
    )

    @admin.display(description="Next send")
    def next_run(self, obj: models.EmailConfig) -> datetime | None:
        val = obj.next_run

        if not val:
            return None

        return val
