from datetime import time, timedelta
from pathlib import Path
from threading import enumerate as running_threads

import pytest
import yaml
from django.conf import settings as django_settings
from django.core.mail.backends.base import BaseEmailBackend
from django.core.management import CommandError, call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.urls import reverse
from django.utils import timezone

from enrichment.models import EmailConfig, RelatedAddress, Slot
from enrichment.schedules import SCHEDULES
from stored_mail.models import OutgoingMessage
from stored_mail.models import RelatedAddress as MessageAddress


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
    MessageAddress.objects.create(
        message=message, name="Reader", address="reader@example.org", field="to"
    )
    return message


def _config(**kwargs) -> EmailConfig:
    config = EmailConfig.objects.create(
        from_name="Sender",
        from_address="sender@example.org",
        **{"report": "all_signups", "schedule": "mon_10am", **kwargs},
    )
    RelatedAddress.objects.create(
        message=config, name="Reader", address="reader@example.org", field="to"
    )
    # Reports are only built when there are slots to report on
    Slot.objects.get_or_create(date=timezone.localdate())
    return config


@pytest.mark.django_db
def test_sends_only_the_enabled_reports_on_the_schedule(mailoutbox):
    sent = _config()
    others = [_config(schedule="mon_2pm"), _config(enabled=False)]

    call_command("send_reports", "mon_10am")

    assert [msg.subject for msg in mailoutbox] == ["Enrichment signups"]
    sent.refresh_from_db()
    assert sent.last_sent is not None
    for config in others:
        config.refresh_from_db()
        assert config.last_sent is None


@pytest.mark.django_db
def test_broken_report_fails_the_run_after_sending(mailoutbox):
    # An unknown report can't be created
    _config(report="nonexistent")
    _queue("Unrelated")

    with pytest.raises(CommandError):
        call_command("send_reports", "mon_10am")

    assert [msg.subject for msg in mailoutbox] == ["Unrelated"]


@pytest.mark.django_db
def test_sends_everything_queued(mailoutbox):
    _queue("First")
    _queue("Second")

    call_command("send_queued_mail")

    assert sorted(msg.subject for msg in mailoutbox) == ["First", "Second"]
    assert not OutgoingMessage.objects.filter(sent_at__isnull=True).exists()


@pytest.mark.django_db
def test_sending_can_be_disabled(settings, mailoutbox):
    settings.STORED_MAIL_SEND_ENABLED = False
    _queue("First")

    call_command("send_queued_mail")

    assert not mailoutbox
    assert OutgoingMessage.objects.get().sent_at is None


@pytest.mark.django_db
def test_failed_send_is_left_for_a_later_run(settings):
    settings.EMAIL_BACKEND = f"{__name__}.BrokenBackend"
    _queue("First")
    _queue("Second")

    call_command("send_queued_mail")

    for message in OutgoingMessage.objects.all():
        assert message.sent_at is None
        assert message.last_send_attempt is not None


def test_every_schedule_has_a_matching_job():
    spec = yaml.safe_load((Path(django_settings.BASE_DIR) / ".do/app.yaml").read_text())
    command = "python manage.py send_reports "
    jobs = [j for j in spec["jobs"] if j["run_command"].startswith(command)]

    assert {j["run_command"].removeprefix(command): j["schedule"] for j in jobs} == {
        key: {"cron": value.cron, "time_zone": django_settings.TIME_ZONE}
        for key, value in SCHEDULES.items()
    }


def _send_now(client, config: EmailConfig, **extra):
    return client.post(
        reverse("admin:enrichment_emailconfig_changelist"),
        {"action": "send_now", "_selected_action": [config.pk], **extra},
    )


@pytest.mark.django_db
def test_send_now_asks_first(client, superuser, static_files, mailoutbox):
    config = _config()
    client.force_login(superuser)

    response = _send_now(client, config)

    assert b"real recipients" in response.content
    assert not OutgoingMessage.objects.exists()
    assert not mailoutbox


# The mail is sent from another thread, which only sees committed data
@pytest.mark.django_db(transaction=True)
def test_send_now_sends(client, superuser, mailoutbox):
    config = _config(enabled=False)
    client.force_login(superuser)

    response = _send_now(client, config, confirm="yes")
    for thread in running_threads():
        if thread.name == "send-queued-mail":
            thread.join(timeout=10)

    assert response.status_code == 302
    assert [msg.subject for msg in mailoutbox] == ["Enrichment signups"]


def _migrate(target: str):
    executor = MigrationExecutor(connection)
    executor.migrate([("enrichment", target)])
    executor.loader.build_graph()
    return executor.loader.project_state([("enrichment", target)]).apps


@pytest.mark.django_db(transaction=True)
def test_existing_send_times_become_schedules():
    old_apps = _migrate("0013_emailconfig_schedule")
    try:
        model = old_apps.get_model("enrichment", "EmailConfig")
        days = ["monday", "tuesday", "wednesday", "thursday", "friday"]
        config = model.objects.create(
            report="all_signups",
            timezone="America/New_York",
            time=time(10),
            saturday=False,
            sunday=False,
            **{day: day in ("monday", "wednesday", "friday") for day in days},
        )

        new_apps = _migrate("0014_set_schedules")

        migrated = new_apps.get_model("enrichment", "EmailConfig").objects
        assert migrated.get(pk=config.pk).schedule == "mon_wed_fri_10am"
    finally:
        call_command("migrate", verbosity=0)
