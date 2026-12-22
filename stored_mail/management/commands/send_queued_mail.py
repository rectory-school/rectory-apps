"""Retry command for queued email"""

from django.conf import settings
from django.core.management.base import BaseCommand

from stored_mail.sending import send_queued


class Command(BaseCommand):
    help = "Send all queued email, including any that failed earlier"

    def handle(self, *args, **opts):
        if settings.STORED_MAIL_SEND_ENABLED:
            send_queued()
