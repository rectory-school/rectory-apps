from collections import Counter
from collections.abc import Callable, Iterable
from datetime import date, datetime, time, timedelta
from threading import Thread
from urllib.parse import urlencode

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin.widgets import AdminDateWidget, AdminSplitDateTime
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.db.models import Count, Q
from django.shortcuts import redirect
from django.template.defaultfilters import pluralize
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.crypto import get_random_string
from django.utils.formats import date_format
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _
from solo.admin import SingletonModelAdmin
from structlog import get_logger

from enrichment import emails, models
from enrichment.slots import get_upcoming_invalid_signups
from enrichment.views import get_monday
from stored_mail.sending import send_queued

log = get_logger(__name__)


class DateFilter(admin.SimpleListFilter):
    title = _("date")
    parameter_name = "date"

    def lookups(self, request, model_admin):
        return (
            ("future", _("Future")),
            ("past", _("Past")),
        )

    def queryset(self, request, queryset):
        if self.value() == "future":
            return queryset.filter(date__gte=date.today())

        if self.value() == "past":
            return queryset.filter(date__lt=date.today())

        return queryset


class SlotForm(forms.ModelForm):
    editable_until = forms.SplitDateTimeField(
        required=False, widget=AdminSplitDateTime()
    )

    class Meta:
        model = models.Slot
        fields = "__all__"  # noqa: DJ007


@admin.register(models.Slot)
class SlotAdmin(admin.ModelAdmin):
    """Admin for slots"""

    list_filter = [DateFilter]
    form = SlotForm
    list_display = ["__str__", "date", "weekday", "editable_until"]
    actions = ["reset_edit_time"]

    def save_model(self, request, obj: models.Slot, form, change) -> None:
        if not obj.editable_until:
            obj.editable_until = default_editable_until(
                obj.date,
                timezone.get_current_timezone(),
            )
        return super().save_model(request, obj, form, change)

    @admin.action(description="Reset edit time", permissions=["change"])
    def reset_edit_time(self, request, queryset):
        for slot in queryset:
            assert isinstance(slot, models.Slot)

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

    def lookups(self, request, model_admin):
        return (
            ("yes", _("Current available")),
            ("no", _("Not currently available")),
        )

    def queryset(self, request, queryset):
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
class OptionAdmin(admin.ModelAdmin):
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
                    "only_available_on",
                    "not_available_on",
                ),
            },
        ),
    )

    def get_queryset(self, request):
        qs = super().get_queryset(request).select_related("teacher")
        qs = qs.annotate(signup_count=Count("signup"))

        return qs

    def save_related(self, request, form, formsets, change) -> None:
        # The slots are many to many, so they aren't saved until this point
        super().save_related(request, form, formsets, change)
        self._warn_unavailable_signups(request, [form.instance])

    def _warn_unavailable_signups(
        self, request, options: Iterable[models.Option]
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
    def disable_today(self, request, queryset):
        # The queryset may be filtered by the end date, so it
        # can't be relied on to have the same options after the update
        options = list(queryset)
        queryset.update(end_date=date.today())
        self._warn_unavailable_signups(request, options)

    @admin.action(description=_("Remove end date"), permissions=["change"])
    def remove_end_date(self, request, queryset):
        queryset.update(end_date=None)

    def has_delete_permission(self, request, obj=None) -> bool:
        # signup_count is added to the queryset in the admin model
        if obj and obj.signup_count > 0:
            return False

        return super().has_delete_permission(request, obj)

    @admin.decorators.display(description="All time signups", ordering="signup_count")
    def disp_signup_count(self, obj):
        return obj.signup_count


class SignupDateFilter(admin.SimpleListFilter):
    title = _("date")
    parameter_name = "date"

    def lookups(self, request, model_admin):
        return (
            ("future", _("Future")),
            ("past", _("Past")),
        )

    def queryset(self, request, queryset):
        if self.value() == "future":
            return queryset.filter(slot__date__gte=date.today())

        if self.value() == "past":
            return queryset.filter(slot__date__lt=date.today())

        return queryset


@admin.register(models.Signup)
class SignupAdmin(admin.ModelAdmin):
    """Signup admin"""

    list_filter = (SignupDateFilter, "option__teacher")
    search_fields = (
        "option__teacher__family_name",
        "option__teacher__given_name",
        "student__given_name",
        "student__family_name",
    )

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("slot", "student", "option", "option__teacher")
        )


@admin.register(models.EditConfig)
class EditConfigAdmin(admin.ModelAdmin):
    """Config for editable config"""

    list_display = ["__str__", "days_before", "time"]


def default_editable_until(for_date: date, tzinfo) -> datetime:
    weekday = for_date.weekday()

    # Default to midnight UTC the day before

    try:
        config: models.EditConfig = models.EditConfig.objects.get(weekday=weekday)
        out = datetime.combine(for_date, config.time)
        out += timedelta(days=config.days_before * -1)
        return tzinfo.localize(out)

    except models.EditConfig.DoesNotExist:
        out = datetime.combine(for_date + timedelta(days=-1), time(23, 59, 59))
        return tzinfo.localize(out)


def upcoming_friday(today: date) -> date:
    return today + timedelta(days=(4 - today.weekday()) % 7)


class SendNowForm(forms.Form):
    start = forms.DateField(widget=AdminDateWidget)
    end = forms.DateField(widget=AdminDateWidget)

    def clean(self):
        data = super().clean()
        start, end = data.get("start"), data.get("end")

        if start and start < timezone.localdate():
            self.add_error("start", "This can't be before today")

        if start and end and end < start:
            self.add_error("end", "This can't be before the start")

        return data


class ReportSettingsAdmin(SingletonModelAdmin):
    """Settings for a report email, with a page to send it on demand"""

    change_form_template = "admin/enrichment/report_settings.html"

    queue: Callable[[date, date], int]
    recipients: str

    fieldsets = (
        (None, {"fields": ("enabled", "from_name", "from_address")}),
        (
            "Additional addresses",
            {
                "fields": (
                    "to_addresses",
                    "cc_addresses",
                    "bcc_addresses",
                    "reply_to_addresses",
                )
            },
        ),
    )

    def get_urls(self):
        opts = self.model._meta
        send_now = path(
            "send-now/",
            self.admin_site.admin_view(self.send_now),
            name=f"{opts.app_label}_{opts.model_name}_send_now",
        )
        return [send_now, *super().get_urls()]

    def send_now(self, request):
        if not self.has_change_permission(request):
            raise PermissionDenied

        today = timezone.localdate()
        defaults = {"start": today, "end": upcoming_friday(today)}

        # Changing the dates reloads the page to preview them. Only the button
        # under the preview posts, so what is sent is what was shown.
        if request.method == "POST":
            form = SendNowForm(request.POST)
        else:
            form = SendNowForm(request.GET if "start" in request.GET else defaults)

        # Each preview can be sent once, so a second click doesn't send it again
        token_key = f"send_now_{self.model._meta.model_name}"
        token = None

        slots = []
        if form.is_valid():
            start, end = form.cleaned_data["start"], form.cleaned_data["end"]

            if request.method == "POST":
                expected = request.session.pop(token_key, None)
                # Don't leave the token usable while the emails are created
                request.session.save()

                if not expected or request.POST.get("token") != expected:
                    self.message_user(
                        request,
                        "This was already submitted or the page was out of date, "
                        "so nothing was sent this time",
                        messages.WARNING,
                    )
                    return redirect(request.path)

                return self._send(request, start, end)

            token = request.session[token_key] = get_random_string(32)

            slots = models.Slot.objects.filter(date__gte=start, date__lte=end).order_by(
                "date", "pk"
            )

        config = self.model.get_solo()
        additional = [
            (field.verbose_name, value)
            for field in self.model._meta.fields
            if field.name.endswith("_addresses")
            and (value := getattr(config, field.name))
        ]

        return TemplateResponse(
            request,
            "admin/enrichment/send_now.html",
            {
                **self.admin_site.each_context(request),
                "title": f"Send now: {config}",
                "opts": self.model._meta,
                "media": self.media + form.media,
                "form": form,
                "slots": slots,
                "token": token,
                "recipients": self.recipients,
                "additional": additional,
            },
        )

    def _send(self, request, start: date, end: date):
        try:
            count = self.queue(start, end)
        except Exception as exc:
            log.exception("Error when sending now", exc=exc)
            self.message_user(request, "Unable to create the emails", messages.ERROR)
            return redirect(request.path)

        message = f"{count} email{pluralize(count)} queued"

        if count and settings.STORED_MAIL_SEND_ENABLED:
            # A large report takes longer to send than a web request is allowed
            Thread(target=_send_then_disconnect, name="send-queued-mail").start()
            message += " and now sending"

        self.message_user(request, message, messages.SUCCESS)
        return redirect(request.path)


def _send_then_disconnect():
    try:
        send_queued()
    finally:
        # The thread has its own database connection
        connection.close()


@admin.register(models.AdviseeSignupsSettings)
class AdviseeSignupsSettingsAdmin(ReportSettingsAdmin):
    queue = staticmethod(emails.queue_advisee_signups)
    recipients = "Every advisee"


@admin.register(models.AdvisorSignupsSettings)
class AdvisorSignupsSettingsAdmin(ReportSettingsAdmin):
    queue = staticmethod(emails.queue_advisor_signups)
    recipients = "Every advisor"


@admin.register(models.FacilitatorSignupsSettings)
class FacilitatorSignupsSettingsAdmin(ReportSettingsAdmin):
    queue = staticmethod(emails.queue_facilitator_signups)
    recipients = "Every facilitator with an option available"


@admin.register(models.AllSignupsSettings)
class AllSignupsSettingsAdmin(ReportSettingsAdmin):
    queue = staticmethod(emails.queue_all_signups)
    recipients = "Only the additional addresses"


@admin.register(models.UnassignedAdvisorsSettings)
class UnassignedAdvisorsSettingsAdmin(ReportSettingsAdmin):
    queue = staticmethod(emails.queue_unassigned_advisors)
    recipients = "Advisors with unassigned advisees"


@admin.register(models.UnassignedAdminsWeekSettings)
class UnassignedAdminsWeekSettingsAdmin(ReportSettingsAdmin):
    queue = staticmethod(emails.queue_unassigned_admins_week)
    recipients = "Only the additional addresses"


@admin.register(models.UnassignedAdminsDaySettings)
class UnassignedAdminsDaySettingsAdmin(ReportSettingsAdmin):
    queue = staticmethod(emails.queue_unassigned_admins_day)
    recipients = "Only the additional addresses"
