"""Scheduled email command"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from enrichment.emails import create_due_messages
from stored_mail.sending import send_queued


class Command(BaseCommand):
    help = "Create any due enrichment emails, then send all queued email"

    def handle(self, *args, **opts):
        succeeded = create_due_messages()

        if settings.STORED_MAIL_SEND_ENABLED:
            send_queued()

        # Fail only after sending, so one broken report doesn't hold up the rest
        if not succeeded:
            raise CommandError("Some enrichment emails could not be created")
