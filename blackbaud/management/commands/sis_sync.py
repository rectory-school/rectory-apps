"""SIS Sync command"""

from typing import Any

from django.core.management.base import CommandParser

from blackbaud.sync import SyncAlreadyRunning, SyncNotEnabled, auto_sync
from core.management.base import JobCommand


class Command(JobCommand):
    help = "Sync with Blackbaud now"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--force",
            action="store_true",
            help="Sync even if syncing is not enabled",
        )

    def handle(self, *args: Any, **opts: Any) -> None:
        try:
            auto_sync(opts["force"])
        except SyncNotEnabled:
            self.stdout.write("Blackbaud sync is not currently enabled")
        except SyncAlreadyRunning:
            self.stdout.write("Blackbaud sync is already running")
