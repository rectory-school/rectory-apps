from enrichment import emails
from enrichment.management.commands._report import ReportCommand
from enrichment.models import UnassignedAdvisorsSettings


class Command(ReportCommand):
    help = "Email advisors their unassigned advisees"
    settings_model = UnassignedAdvisorsSettings
    queue = staticmethod(emails.queue_unassigned_advisors)
