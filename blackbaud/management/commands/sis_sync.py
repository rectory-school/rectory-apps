"""SIS Sync command"""

from django.core.management.base import BaseCommand

from blackbaud.models import SyncConfig
from blackbaud.sync import auto_sync


class Command(BaseCommand):
    help = "Sync with Blackbaud now, regardless of when it last ran"

    def add_arguments(self, parser):
        parser.add_argument(
            "--force",
            action="store_true",
            help="Sync even if syncing is not enabled",
        )

    def handle(self, *args, **opts):
        if not (opts["force"] or SyncConfig.get_solo().sync_enabled):
            self.stdout.write("Blackbaud sync is not currently enabled")
            return

        auto_sync(True)
