"""The hourly scheduled job"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from structlog import get_logger
from structlog.stdlib import BoundLogger

from enrichment.emails import queue_due_reports
from stored_mail.sending import send_queued

log: BoundLogger = get_logger(__name__)


class Command(BaseCommand):
    help = "Queue the reports that are due, and send queued mail"

    def handle(self, *args, **opts):
        problems: list[str] = []

        if failed := queue_due_reports(timezone.now()):
            problems.append(f"{failed} reports could not be queued")

        if settings.STORED_MAIL_SEND_ENABLED:
            if failed := send_queued():
                problems.append(f"{failed} emails could not be sent")

        # A failed command is what raises the alert for a scheduled job
        if problems:
            raise CommandError(", ".join(problems))
