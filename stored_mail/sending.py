"""Sending of queued email"""

from datetime import timedelta

from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone
from loguru import logger

from core.tracing import traced

from . import models

# A little under an hour, so a failure is retried on the next hourly tick
RETRY_AFTER = timedelta(minutes=50)


def _ready_to_send() -> QuerySet[models.OutgoingMessage]:
    last_attempt_query = Q(last_send_attempt__isnull=True) | Q(
        last_send_attempt__lte=timezone.now() - RETRY_AFTER
    )

    return models.OutgoingMessage.objects.filter(
        last_attempt_query, sent_at__isnull=True, discard_after__gt=timezone.now()
    )


@traced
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
            logger.bind(message_id=to_send.pk).info("Sending message")
            to_send.get_django_email().send()
            to_send.sent_at = timezone.now()
            to_send.last_send_attempt = None
            logger.bind(message_id=to_send.pk).info("Message sent")

        # The last send attempt has to be saved, which can't happen if the
        # exception leaves the transaction
        except Exception:
            logger.bind(message_id=to_send.pk).exception("Unable to send email")
            to_send.last_send_attempt = timezone.now()

        to_send.save()
        return to_send.sent_at is not None
