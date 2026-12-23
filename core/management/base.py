"""Base class for the commands that run as scheduled jobs"""

from django.core.management.base import BaseCommand
from loguru import logger


class JobCommand(BaseCommand):
    """Tags every log line with the job, and logs failures rather than printing them"""

    def execute(self, *args, **options):
        job = type(self).__module__.rsplit(".", 1)[-1]

        with logger.contextualize(job=job):
            try:
                return super().execute(*args, **options)
            except Exception:
                # Under call_command, the caller handles the exception
                if not self._called_from_command_line:
                    raise

                logger.exception("Job failed")
                raise SystemExit(1) from None
