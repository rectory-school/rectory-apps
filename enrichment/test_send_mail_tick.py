from datetime import timedelta

import pytest
from django.core.mail.backends.base import BaseEmailBackend
from django.core.management import CommandError, call_command
from django.utils import timezone

from enrichment.models import EmailConfig, Slot
from stored_mail.models import OutgoingMessage, RelatedAddress


class BrokenBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        raise ConnectionError("The mail server is down")


def _queue(subject: str) -> OutgoingMessage:
    message = OutgoingMessage.objects.create(
        from_name="Sender",
        from_address="sender@example.org",
        subject=subject,
        text="Body",
        discard_after=timezone.now() + timedelta(days=1),
    )
    RelatedAddress.objects.create(
        message=message, name="Reader", address="reader@example.org", field="to"
    )
    return message


@pytest.mark.django_db
def test_sends_everything_queued(mailoutbox):
    _queue("First")
    _queue("Second")

    call_command("send_mail_tick")

    assert sorted(msg.subject for msg in mailoutbox) == ["First", "Second"]
    assert not OutgoingMessage.objects.filter(sent_at__isnull=True).exists()


@pytest.mark.django_db
def test_sending_can_be_disabled(settings, mailoutbox):
    settings.STORED_MAIL_SEND_ENABLED = False
    _queue("First")

    call_command("send_mail_tick")

    assert not mailoutbox
    assert OutgoingMessage.objects.get().sent_at is None


@pytest.mark.django_db
def test_failed_send_is_left_for_a_later_run(settings):
    settings.EMAIL_BACKEND = f"{__name__}.BrokenBackend"
    _queue("First")
    _queue("Second")

    call_command("send_mail_tick")

    for message in OutgoingMessage.objects.all():
        assert message.sent_at is None
        assert message.last_send_attempt is not None


@pytest.mark.django_db
def test_broken_report_fails_the_run_after_sending(mailoutbox):
    # An unknown report can't be created
    config = EmailConfig.objects.create(
        from_name="Sender",
        from_address="sender@example.org",
        report="nonexistent",
        time="00:00",
        end=7,
        **{
            day: True
            for day in (
                "monday",
                "tuesday",
                "wednesday",
                "thursday",
                "friday",
                "saturday",
                "sunday",
            )
        },
    )
    EmailConfig.objects.filter(pk=config.pk).update(
        created_at=timezone.now() - timedelta(days=3)
    )
    # Reports are only built when there are slots to report on
    Slot.objects.create(date=timezone.localdate())
    _queue("Unrelated")

    with pytest.raises(CommandError):
        call_command("send_mail_tick")

    assert [msg.subject for msg in mailoutbox] == ["Unrelated"]
