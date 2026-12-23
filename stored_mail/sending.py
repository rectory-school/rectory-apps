"""Sending of queued email"""

from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from structlog import get_logger
from structlog.stdlib import BoundLogger

from . import models

log: BoundLogger = get_logger(__name__)

# A little under an hour, so a failure is retried on the next hourly tick
RETRY_AFTER = timedelta(minutes=50)


def send_queued() -> int:
    """Send every email that is ready to go, and return how many failed"""

    failed = 0
    last_attempt_query = Q(last_send_attempt__isnull=True) | Q(
        last_send_attempt__lte=timezone.now() - RETRY_AFTER
    )

    with transaction.atomic():
        # The lock stops an overlapping run from sending the same messages
        messages = models.OutgoingMessage.objects.select_for_update(
            skip_locked=True
        ).filter(
            last_attempt_query, sent_at__isnull=True, discard_after__gt=timezone.now()
        )

        for message in messages:
            try:
                log.info("Sending message", message_id=message.pk)
                message.get_django_email().send()
                message.sent_at = timezone.now()
                message.last_send_attempt = None
                log.info("Message sent", message_id=message.pk)

            # One bad message must not stop the rest, or roll back those sent
            except Exception:
                log.exception("Unable to send email", message_id=message.pk)
                message.last_send_attempt = timezone.now()
                failed += 1

            message.save()

    return failed
