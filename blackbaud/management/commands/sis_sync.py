"""SIS Sync command"""

from blackbaud.sync import SyncAlreadyRunning, SyncNotEnabled, auto_sync
from core.management.base import JobCommand


class Command(JobCommand):
    help = "Sync with Blackbaud now"

    def add_arguments(self, parser):
        parser.add_argument(
            "--force",
            action="store_true",
            help="Sync even if syncing is not enabled",
        )

    def handle(self, *args, **opts):
        try:
            auto_sync(opts["force"])
        except SyncNotEnabled:
            self.stdout.write("Blackbaud sync is not currently enabled")
        except SyncAlreadyRunning:
            self.stdout.write("Blackbaud sync is already running")
