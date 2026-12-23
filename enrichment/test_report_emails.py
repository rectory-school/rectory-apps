"""Tests for queuing and sending the report emails"""

from datetime import date, timedelta
from pathlib import Path
from shlex import split
from threading import enumerate as running_threads

import pytest
import yaml
from django.conf import settings as django_settings
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.core.mail.backends.base import BaseEmailBackend
from django.core.management import CommandError, call_command, load_command_class
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from enrichment.admin import upcoming_friday
from enrichment.models import (
    AllSignupsSettings,
    Slot,
    parse_addresses,
    validate_addresses,
)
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


def _enable(**kwargs) -> AllSignupsSettings:
    config = AllSignupsSettings.get_solo()
    config.enabled = True
    config.to_addresses = "Reader <reader@example.org>"
    for name, value in kwargs.items():
        setattr(config, name, value)
    config.save()
    return config


def _slot(days: int) -> Slot:
    return Slot.objects.create(date=timezone.localdate() + timedelta(days=days))


def _run(*args: str):
    call_command("email_all_signups", *args)


@pytest.mark.django_db
def test_command_queues_and_sends(mailoutbox):
    _enable()
    _slot(1)

    _run("--days-ahead", "1")

    assert [msg.subject for msg in mailoutbox] == ["Enrichment signups"]
    assert mailoutbox[0].to == ["Reader <reader@example.org>"]


@pytest.mark.django_db
def test_no_send_only_queues(mailoutbox):
    _enable()
    _slot(1)

    _run("--days-ahead", "1", "--no-send")

    assert not mailoutbox
    assert OutgoingMessage.objects.get().sent_at is None


@pytest.mark.django_db
@pytest.mark.parametrize(
    "days,queued", [(["1"], 0), (["2"], 1), (["0", "4"], 1), (["3", "4"], 0)]
)
def test_days_ahead_picks_the_slots(days: list[str], queued: int):
    _enable()
    _slot(2)

    _run("--no-send", "--days-ahead", *days)

    assert OutgoingMessage.objects.count() == queued


@pytest.mark.django_db
@pytest.mark.parametrize("days", [["-1"], ["3", "2"], ["1", "2", "3"]])
def test_rejects_bad_days_ahead(days: list[str]):
    with pytest.raises(CommandError):
        _run("--days-ahead", *days)


@pytest.mark.django_db
def test_disabled_report_is_not_queued(mailoutbox):
    _enable(enabled=False)
    _slot(1)
    _queue("Unrelated")

    _run("--days-ahead", "1")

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

    with pytest.raises(CommandError, match="2 queued emails"):
        call_command("send_queued_mail")

    for message in OutgoingMessage.objects.all():
        assert message.sent_at is None
        assert message.last_send_attempt is not None


@pytest.mark.django_db
def test_report_command_fails_when_sending_fails(settings):
    settings.EMAIL_BACKEND = f"{__name__}.BrokenBackend"
    _enable()
    _slot(1)

    with pytest.raises(CommandError, match="1 queued emails"):
        _run("--days-ahead", "1")

    assert OutgoingMessage.objects.get().last_send_attempt is not None


def test_scheduled_commands_are_valid():
    spec = yaml.safe_load((Path(django_settings.BASE_DIR) / ".do/app.yaml").read_text())
    scheduled = [
        split(job["run_command"])[2:]
        for job in spec["jobs"]
        if "schedule" in job and " email_" in job["run_command"]
    ]

    for name, *args in scheduled:
        command = load_command_class("enrichment", name)
        command.create_parser("manage.py", name).parse_args(args)

    commands = Path(django_settings.BASE_DIR) / "enrichment/management/commands"
    assert {name for name, *_ in scheduled} == {
        path.stem for path in commands.glob("email_*.py")
    }


def test_parse_addresses():
    value = "Smith, Jane <jane@example.org>\n\n  joe@example.org  "

    assert parse_addresses(value) == [
        ("Smith, Jane", "jane@example.org"),
        ("", "joe@example.org"),
    ]


@pytest.mark.parametrize(
    "value",
    [
        "Jane <jane@example.org>, Joe <joe@example.org>",
        "jane@example.org, Joe <joe@example.org>",
        "jane@example.org, joe@example.org",
    ],
)
def test_rejects_several_addresses_on_a_line(value: str):
    with pytest.raises(ValidationError):
        validate_addresses(value)


def test_accepts_one_address_per_line():
    validate_addresses("Smith, Jane <jane@example.org>\njoe@example.org")


@pytest.mark.parametrize(
    "today,friday",
    [
        (date(2026, 12, 21), date(2026, 12, 25)),  # Monday
        (date(2026, 12, 25), date(2026, 12, 25)),  # Friday
        (date(2026, 12, 26), date(2027, 1, 1)),  # Saturday
    ],
)
def test_upcoming_friday(today: date, friday: date):
    assert upcoming_friday(today) == friday


def _url() -> str:
    return reverse("admin:enrichment_allsignupssettings_send_now")


@pytest.mark.django_db
def test_send_now_previews_without_sending(client, superuser, static_files):
    _enable()
    _slot(0)
    client.force_login(superuser)

    response = client.get(_url())

    today = timezone.localdate()
    assert response.context["form"].data == {
        "start": today,
        "end": upcoming_friday(today),
    }
    assert b"reader@example.org" in response.content
    assert b"real recipients" in response.content
    assert not OutgoingMessage.objects.exists()

    settings_page = client.get(
        reverse("admin:enrichment_allsignupssettings_changelist")
    )
    assert _url().encode() in settings_page.content


@pytest.mark.django_db
def test_send_now_rejects_past_dates(client, superuser, static_files):
    _enable()
    _slot(-1)
    client.force_login(superuser)
    yesterday = timezone.localdate() - timedelta(days=1)

    response = client.post(_url(), {"start": yesterday, "end": yesterday})

    assert "start" in response.context["form"].errors
    assert not OutgoingMessage.objects.exists()


# The mail is sent from another thread, which only sees committed data
@pytest.mark.django_db(transaction=True)
def test_send_now_sends_once_even_when_not_scheduled(
    client, superuser, mailoutbox, static_files
):
    _enable(enabled=False)
    slot = _slot(1)
    client.force_login(superuser)

    data = {"start": slot.date, "end": slot.date}
    data["token"] = client.get(_url(), data).context["token"]
    response = client.post(_url(), data)
    second_click = client.post(_url(), data)
    for thread in running_threads():
        if thread.name == "send-queued-mail":
            thread.join(timeout=10)

    assert response.status_code == second_click.status_code == 302
    assert [msg.subject for msg in mailoutbox] == ["Enrichment signups"]


@pytest.mark.django_db
def test_send_now_requires_a_preview(client, superuser):
    _enable()
    slot = _slot(1)
    client.force_login(superuser)

    client.post(_url(), {"start": slot.date, "end": slot.date})

    assert not OutgoingMessage.objects.exists()


@pytest.mark.django_db
def test_send_now_requires_change_permission(client):
    user = User.objects.create(email="staff@example.org", is_staff=True)
    user.user_permissions.add(
        Permission.objects.get(codename="view_allsignupssettings")
    )
    client.force_login(user)

    assert client.get(_url()).status_code == 403


def _migrate(target: str):
    executor = MigrationExecutor(connection)
    executor.migrate([("enrichment", target)])
    executor.loader.build_graph()
    return executor.loader.project_state([("enrichment", target)]).apps


@pytest.mark.django_db(transaction=True)
def test_existing_email_configs_become_settings():
    old_apps = _migrate("0013_report_settings")
    try:
        EmailConfig = old_apps.get_model("enrichment", "EmailConfig")
        Address = old_apps.get_model("enrichment", "RelatedAddress")

        for start, end, reader in ((0, 4, "week"), (1, 1, "day")):
            config = EmailConfig.objects.create(
                report="unassigned_admin",
                from_name="Sender",
                from_address="sender@example.org",
                start=start,
                end=end,
                time="10:00",
                **{
                    day: False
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
            Address.objects.create(
                message=config,
                name="Reader",
                address=f"{reader}@example.org",
                field="bcc",
            )

        new_apps = _migrate("0014_copy_report_settings")

        for name, reader in (("Week", "week"), ("Day", "day")):
            model = new_apps.get_model("enrichment", f"UnassignedAdmins{name}Settings")
            copied = model.objects.get()
            assert copied.enabled
            assert copied.bcc_addresses == f"Reader <{reader}@example.org>"

        other = new_apps.get_model("enrichment", "AllSignupsSettings").objects.get()
        assert not other.enabled
    finally:
        call_command("migrate", verbosity=0)
