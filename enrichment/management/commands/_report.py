"""The shared part of the report email commands"""

from collections.abc import Callable
from datetime import date, timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from enrichment.models import ReportSettings
from stored_mail.sending import send_queued


class ReportCommand(BaseCommand):
    settings_model: type[ReportSettings]
    queue: Callable[[date, date], int]

    def add_arguments(self, parser):
        parser.add_argument(
            "--days-ahead",
            type=int,
            nargs="+",
            required=True,
            metavar="DAYS",
            help="One day, or the first and last day, counted from today",
        )
        parser.add_argument(
            "--no-send",
            action="store_true",
            help="Queue the emails without sending anything",
        )

    def handle(self, *args, **opts):
        days = opts["days_ahead"]

        if len(days) > 2 or days[0] < 0 or days[-1] < days[0]:
            raise CommandError("--days-ahead takes a day, or a first and last day")

        today = timezone.localdate()
        error: Exception | None = None
        failed = 0

        if self.settings_model.get_solo().enabled:
            try:
                count = self.queue(
                    today + timedelta(days=days[0]), today + timedelta(days=days[-1])
                )
                self.stdout.write(f"Queued {count} emails")
            except Exception as exc:
                error = exc
        else:
            self.stdout.write("This report is not enabled")

        if not opts["no_send"] and settings.STORED_MAIL_SEND_ENABLED:
            failed = send_queued()

        # Fail only after sending, so a broken report doesn't hold up the queue
        if error:
            raise CommandError("The emails could not be created") from error

        if failed:
            raise CommandError(f"{failed} queued emails could not be sent")
