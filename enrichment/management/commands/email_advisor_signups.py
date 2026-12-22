from enrichment import emails
from enrichment.management.commands._report import ReportCommand
from enrichment.models import AdvisorSignupsSettings


class Command(ReportCommand):
    help = "Email advisors where their advisees are"
    settings_model = AdvisorSignupsSettings
    queue = staticmethod(emails.queue_advisor_signups)
