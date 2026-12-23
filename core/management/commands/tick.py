"""The hourly scheduled job"""

from typing import Any

from django.conf import settings
from django.core.management.base import CommandError
from django.utils import timezone

from core.management.base import JobCommand
from enrichment.emails import queue_due_reports
from stored_mail.cleanup import delete_old_messages
from stored_mail.sending import send_queued


class Command(JobCommand):
    help = "Queue the reports that are due, send queued mail, and delete old mail"

    def handle(self, *args: Any, **opts: Any) -> None:
        problems: list[str] = []

        if failed := queue_due_reports(timezone.now()):
            problems.append(f"{failed} reports could not be queued")

        if settings.STORED_MAIL_SEND_ENABLED:
            if failed := send_queued():
                problems.append(f"{failed} emails could not be sent")

        delete_old_messages()

        # A failed command is what raises the alert for a scheduled job
        if problems:
            raise CommandError(", ".join(problems))
