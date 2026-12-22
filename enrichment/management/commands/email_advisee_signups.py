from enrichment import emails
from enrichment.management.commands._report import ReportCommand
from enrichment.models import AdviseeSignupsSettings


class Command(ReportCommand):
    help = "Email advisees their assignments"
    settings_model = AdviseeSignupsSettings
    queue = staticmethod(emails.queue_advisee_signups)
