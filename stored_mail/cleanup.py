"""Deletion of old email"""

from datetime import timedelta
from itertools import batched

from django.utils import timezone
from loguru import logger

from core.tracing import traced

from .models import OutgoingMessage

KEEP_FOR = timedelta(days=365)

# Django loads each message to delete it, and all of them may not fit in memory
BATCH_SIZE = 500


@traced
def delete_old_messages() -> None:
    """Delete messages from over a year ago, whether or not they were sent"""

    old = OutgoingMessage.objects.filter(created_at__lt=timezone.now() - KEEP_FOR)
    pks = list(old.values_list("pk", flat=True))

    for batch in batched(pks, BATCH_SIZE):
        OutgoingMessage.objects.filter(pk__in=batch).delete()

    if pks:
        logger.bind(count=len(pks)).info("Deleted old messages")
