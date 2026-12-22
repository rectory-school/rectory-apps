from enrichment import emails
from enrichment.management.commands._report import ReportCommand
from enrichment.models import AllSignupsSettings


class Command(ReportCommand):
    help = "Email the full signup report"
    settings_model = AllSignupsSettings
    queue = staticmethod(emails.queue_all_signups)
