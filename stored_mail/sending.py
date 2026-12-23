"""Sending of queued email"""

from datetime import timedelta

from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone
from structlog import get_logger
from structlog.stdlib import BoundLogger

from . import models

log: BoundLogger = get_logger(__name__)

# A little under an hour, so a failure is retried on the next hourly tick
RETRY_AFTER = timedelta(minutes=50)


def _ready_to_send() -> QuerySet[models.OutgoingMessage]:
    last_attempt_query = Q(last_send_attempt__isnull=True) | Q(
        last_send_attempt__lte=timezone.now() - RETRY_AFTER
    )

    return models.OutgoingMessage.objects.filter(
        last_attempt_query, sent_at__isnull=True, discard_after__gt=timezone.now()
    )


def send_queued() -> int:
    """Send every email that is ready to go, and return how many failed"""

    failed = 0

    for pk in list(_ready_to_send().values_list("pk", flat=True)):
        if not _send_one(pk):
            failed += 1

    return failed


def _send_one(pk: int) -> bool:
    """Send one email, returning False if that failed"""

    # Each send happens within its own transaction, so it is recorded as soon as
    # it goes. A run that is stopped partway doesn't send earlier messages again.
    with transaction.atomic():
        to_send = (
            _ready_to_send().select_for_update(skip_locked=True).filter(pk=pk).first()
        )

        # Another process has sent it, or is sending it now
        if not to_send:
            return True

        try:
            log.info("Sending message", message_id=to_send.pk)
            to_send.get_django_email().send()
            to_send.sent_at = timezone.now()
            to_send.last_send_attempt = None
            log.info("Message sent", message_id=to_send.pk)

        # The last send attempt has to be saved, which can't happen if the
        # exception leaves the transaction
        except Exception:
            log.exception("Unable to send email", message_id=to_send.pk)
            to_send.last_send_attempt = timezone.now()

        to_send.save()
        return to_send.sent_at is not None
