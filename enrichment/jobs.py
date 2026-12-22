"""Scheduled jobs for enrichment"""

import structlog
from django.db import transaction
from django.utils import timezone
from job_runner.environment import RunEnv
from job_runner.registration import register_job

from .emails import execute_job
from .models import EmailConfig

log = structlog.get_logger()


@register_job(60)
def tick_emails(env: RunEnv):
    log.debug("Beginning email tick")
    now = timezone.now()

    with transaction.atomic():
        for job in EmailConfig.objects.select_for_update().filter(enabled=True):
            if env.is_stopping:
                return

            next_run = job.next_run
            if not next_run:
                continue

            if next_run <= now:
                log.info("Preparing enrichment outgoing emails", job=job)

                # The exception has to leave the atomic block for the messages
                # created before the failure to be rolled back. Otherwise they
                # would be sent, and then created again on the next tick.
                try:
                    with transaction.atomic():
                        execute_job(job, next_run.date())
                    log.info("Finished creating outgoing emails", job=job)
                except Exception as exc:
                    log.exception("Error when running job", exc=exc)
