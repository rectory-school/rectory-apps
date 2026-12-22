from enrichment import emails
from enrichment.management.commands._report import ReportCommand
from enrichment.models import FacilitatorSignupsSettings


class Command(ReportCommand):
    help = "Email facilitators who is coming"
    settings_model = FacilitatorSignupsSettings
    queue = staticmethod(emails.queue_facilitator_signups)
