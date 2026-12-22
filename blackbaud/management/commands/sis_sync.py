"""SIS Sync command"""

from django.core.management.base import BaseCommand

from blackbaud.sync import SyncNotEnabled, auto_sync


class Command(BaseCommand):
    help = "Run SIS sync job"

    def handle(self, *args, **opts):
        try:
            auto_sync()
        except SyncNotEnabled:
            self.stdout.write("Sync is not currently enabled")
