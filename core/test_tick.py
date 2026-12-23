"""Tests for the hourly job"""

from datetime import time, timedelta

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from blackbaud.models import Teacher
from enrichment.models import EmailConfig, Option, Slot
from stored_mail import cleanup
from stored_mail.models import ExtraHeader, OutgoingMessage, RelatedAddress


@pytest.fixture()
def report(db, settings) -> EmailConfig:
    """A report which is due, with one facilitator to send it to"""

    settings.STORED_MAIL_SEND_ENABLED = True
    today = timezone.localdate()

    Slot.objects.create(date=today + timedelta(days=1))
    _add_facilitator("first")

    return EmailConfig.objects.create(
        report="facilitator_signups",
        from_name="Enrichment",
        from_address="server@example.org",
        time=time(0),
        end=14,
        **dict.fromkeys(
            [
                "monday",
                "tuesday",
                "wednesday",
                "thursday",
                "friday",
                "saturday",
                "sunday",
            ],
            True,
        ),
    )


def _add_facilitator(name: str):
    teacher = Teacher.objects.create(
        sis_id=name,
        active=True,
        given_name=name,
        family_name=name,
        email=f"{name}@example.org",
    )
    Option.objects.create(
        teacher=teacher,
        location="Library",
        start_date=timezone.localdate() - timedelta(days=30),
    )


def test_due_report_is_sent_once(report: EmailConfig, mailoutbox):
    call_command("tick")
    call_command("tick")

    assert [msg.to for msg in mailoutbox] == [["first first <first@example.org>"]]
    report.refresh_from_db()
    assert report.last_sent is not None


def test_disabled_report_is_not_sent(report: EmailConfig, mailoutbox):
    report.enabled = False
    report.save()

    call_command("tick")

    assert not mailoutbox


def test_failed_report_leaves_no_messages(report: EmailConfig, settings, tmp_path):
    # Reports go to facilitators in name order, so this one fails partway through
    _add_facilitator("second")
    template_dir = tmp_path / "enrichment" / "email"
    template_dir.mkdir(parents=True)
    (template_dir / "facilitator_signups.txt").write_text(
        "{% if teacher.email == 'second@example.org' %}{% url 'missing' %}{% endif %}"
    )
    settings.TEMPLATES = [{**settings.TEMPLATES[0], "DIRS": [tmp_path]}]

    with pytest.raises(CommandError, match="1 reports could not be queued"):
        call_command("tick")

    assert not OutgoingMessage.objects.exists()
    report.refresh_from_db()
    assert report.last_sent is None


def test_unsent_mail_is_retried_on_a_later_tick(report, settings):
    # Nothing is listening on this port, so sending fails
    working_backend = settings.EMAIL_BACKEND
    settings.EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    settings.EMAIL_HOST = "127.0.0.1"
    settings.EMAIL_PORT = 1

    with pytest.raises(CommandError, match="1 emails could not be sent"):
        call_command("tick")

    # The next tick is slightly less than an hour after the failed attempt
    settings.EMAIL_BACKEND = working_backend
    message = OutgoingMessage.objects.get()
    message.last_send_attempt = timezone.now() - timedelta(minutes=59)
    message.save()

    call_command("tick")

    message.refresh_from_db()
    assert message.sent_at is not None


def test_sending_can_be_turned_off(report, settings, mailoutbox):
    settings.STORED_MAIL_SEND_ENABLED = False

    call_command("tick")

    assert not mailoutbox
    assert OutgoingMessage.objects.count() == 1


def test_mail_is_deleted_after_a_year(db, monkeypatch):
    # More than one batch
    monkeypatch.setattr(cleanup, "BATCH_SIZE", 2)
    now = timezone.now()

    def add(age: timedelta, sent: bool) -> OutgoingMessage:
        message = OutgoingMessage.objects.create(
            from_address="server@example.org",
            discard_after=now - age + timedelta(days=1),
            sent_at=now - age if sent else None,
        )
        RelatedAddress.objects.create(
            message=message, field="to", address="to@example.org"
        )
        ExtraHeader.objects.create(message=message, key="X-Test", value="1")
        # Creating it always sets this to the current time
        OutgoingMessage.objects.filter(pk=message.pk).update(created_at=now - age)
        return message

    for _ in range(2):
        add(timedelta(days=366), sent=True)
        add(timedelta(days=366), sent=False)

    kept = add(timedelta(days=364), sent=True)

    call_command("tick")

    assert list(OutgoingMessage.objects.all()) == [kept]
    assert [obj.message for obj in RelatedAddress.objects.all()] == [kept]
    assert [obj.message for obj in ExtraHeader.objects.all()] == [kept]
