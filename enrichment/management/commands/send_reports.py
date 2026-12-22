"""Scheduled email command"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from enrichment.emails import create_scheduled_messages
from enrichment.schedules import SCHEDULES
from stored_mail.sending import send_queued


class Command(BaseCommand):
    help = "Create the enrichment emails on a schedule, then send all queued email"

    def add_arguments(self, parser):
        parser.add_argument("schedule", choices=SCHEDULES)

    def handle(self, *args, **opts):
        succeeded = create_scheduled_messages(opts["schedule"])

        if settings.STORED_MAIL_SEND_ENABLED:
            send_queued()

        # Fail only after sending, so one broken report doesn't hold up the rest
        if not succeeded:
            raise CommandError("Some enrichment emails could not be created")
