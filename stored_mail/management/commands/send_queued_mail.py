"""Retry command for queued email"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from stored_mail.sending import send_queued


class Command(BaseCommand):
    help = "Send all queued email, including any that failed earlier"

    def handle(self, *args, **opts):
        if settings.STORED_MAIL_SEND_ENABLED:
            # A failed command is what raises the alert for a scheduled job
            if failed := send_queued():
                raise CommandError(f"{failed} queued emails could not be sent")
