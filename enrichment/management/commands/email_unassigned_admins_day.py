from enrichment import emails
from enrichment.management.commands._report import ReportCommand
from enrichment.models import UnassignedAdminsDaySettings


class Command(ReportCommand):
    help = "Email admins the unassigned advisees for the next day"
    settings_model = UnassignedAdminsDaySettings
    queue = staticmethod(emails.queue_unassigned_admins_day)
