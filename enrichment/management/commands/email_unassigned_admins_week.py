from enrichment import emails
from enrichment.management.commands._report import ReportCommand
from enrichment.models import UnassignedAdminsWeekSettings


class Command(ReportCommand):
    help = "Email admins the unassigned advisees for the week"
    settings_model = UnassignedAdminsWeekSettings
    queue = staticmethod(emails.queue_unassigned_admins_week)
