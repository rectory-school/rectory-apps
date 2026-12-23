"""Admin for stored email"""

from collections.abc import Iterable

from django.contrib import admin
from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django_stubs_ext import StrOrPromise

from . import models


class ViewOnlyAdminMixin:
    """Admin view for mixin that provides view-only access"""

    def has_add_permission(self, request: HttpRequest) -> bool:
        """Nobody can add items to a view only model"""

        del request

        return False

    def has_delete_permission(self, request: HttpRequest, obj: object = None) -> bool:
        """Nobody can delete items from a view only model"""

        del request, obj

        return False

    def has_change_permission(self, request: HttpRequest, obj: object = None) -> bool:
        """Nobody can change items on a view only model"""

        del request, obj

        return False


class RelatedAddressInline(
    admin.TabularInline[models.RelatedAddress, models.OutgoingMessage]
):
    """Inline for a send address"""

    model = models.RelatedAddress


class ExtraHeaderInline(
    admin.TabularInline[models.ExtraHeader, models.OutgoingMessage]
):
    """Inline for extra headers"""

    model = models.ExtraHeader


class OutgoingMailAdminSentStatus(admin.SimpleListFilter):
    """Basic filter for outgoing mail status"""

    title = _("status")
    parameter_name = "status"

    def lookups(
        self, request: HttpRequest, model_admin: admin.ModelAdmin
    ) -> Iterable[tuple[str, StrOrPromise]]:
        return (
            ("sent", _("Sent")),
            ("unsent", _("Unsent")),
            ("discarded", _("Discarded")),
        )

    def queryset(
        self, request: HttpRequest, queryset: QuerySet[models.OutgoingMessage]
    ) -> QuerySet[models.OutgoingMessage] | None:
        if self.value() == "sent":
            return queryset.filter(sent_at__isnull=False)

        if self.value() == "discarded":
            return queryset.filter(
                sent_at__isnull=True, discard_after__lte=timezone.now()
            )

        if self.value() == "unsent":
            return queryset.filter(
                sent_at__isnull=True, discard_after__gt=timezone.now()
            )

        return None


@admin.register(models.OutgoingMessage)
class OutgoingMailAdmin(ViewOnlyAdminMixin, admin.ModelAdmin[models.OutgoingMessage]):
    """Admin for outgoing mail"""

    inlines = [RelatedAddressInline, ExtraHeaderInline]
    list_filter = [OutgoingMailAdminSentStatus, "sent_at", "created_at"]
    list_display = ["pk", "subject", "created_at", "sent_at", "last_send_attempt"]

    fields = [
        "from_name",
        "from_address",
        "subject",
        "created_at",
        "discard_after",
        "last_send_attempt",
        "sent_at",
        "encoded",
    ]
    readonly_fields = ["encoded"]

    @admin.display(description="Encoded Message")
    def encoded(self, obj: models.OutgoingMessage | None = None) -> str:
        """Encoded display helper"""

        if obj:
            return str(obj.get_django_email().message())

        return ""
