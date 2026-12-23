from datetime import UTC, datetime
from importlib import import_module

import pytest
from django.apps import apps
from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from accounts.models import User
from enrichment.models import Option

migration = import_module("accounts.migrations.0007_replace_admin_login_with_is_staff")


@pytest.fixture()
def admin_login() -> Permission:
    """The permission as it was before the migration"""

    return Permission.objects.create(
        content_type=ContentType.objects.get_for_model(User),
        codename="admin_login",
        name="Can log into admin site",
    )


def run_migration() -> None:
    migration.replace_admin_login_with_is_staff(apps, None)


def is_staff(user: User) -> bool:
    user.refresh_from_db()
    return user.is_staff


@pytest.mark.django_db
def test_superuser_becomes_staff(admin_login):
    user = User.objects.create(email="super@example.org", is_superuser=True)

    run_migration()

    assert is_staff(user)


@pytest.mark.django_db
def test_direct_permission_becomes_staff(admin_login):
    user = User.objects.create(email="direct@example.org")
    user.user_permissions.add(admin_login)

    run_migration()

    assert is_staff(user)


@pytest.mark.django_db
def test_group_permission_becomes_staff(admin_login):
    user = User.objects.create(email="grouped@example.org")
    group = Group.objects.create(name="Admins")
    group.permissions.add(admin_login)
    user.groups.add(group)

    run_migration()

    assert is_staff(user)


@pytest.mark.django_db
def test_other_users_are_left_alone(admin_login):
    user = User.objects.create(email="other@example.org")
    group = Group.objects.create(name="Others")
    group.permissions.add(Permission.objects.get(codename="view_user"))
    user.groups.add(group)

    run_migration()

    assert not is_staff(user)


@pytest.mark.django_db
def test_permission_is_removed(admin_login):
    run_migration()

    assert not Permission.objects.filter(codename="admin_login").exists()


def migrate_accounts(name: str) -> None:
    MigrationExecutor(connection).migrate([("accounts", name)])


@pytest.fixture()
def case_sensitive_emails(transactional_db):
    """Go back to before emails ignored case, for the test to migrate forward"""

    if connection.vendor != "postgresql":
        pytest.skip("Django can only reverse this migration on Postgres")

    migrate_accounts("0007_replace_admin_login_with_is_staff")
    yield
    User.objects.all().delete()
    migrate_accounts("0008_case_insensitive_user_email")


def test_users_with_the_same_email_are_merged(case_sensitive_emails):
    """This runs the real migration, as Postgres can refuse to alter a changed table"""

    shared, extra = (Group.objects.create(name=name) for name in ("Shared", "Extra"))
    permission = Permission.objects.get(codename="view_user")
    old = User.objects.create(email="Pat@example.org", is_staff=True)
    old.groups.add(shared, extra)
    old.user_permissions.add(permission)
    never = User.objects.create(email="PAT@example.org", allow_google_hd_bypass=True)
    recent = User.objects.create(
        email="pat@example.org", last_login=datetime(2026, 12, 1, tzinfo=UTC)
    )
    recent.groups.add(shared)
    other = User.objects.create(email="other@example.org")
    entry = LogEntry.objects.create(user=old, object_repr="Something", action_flag=1)
    history = Option.history.model.objects.create(
        id=1,
        start_date=datetime(2026, 9, 1).date(),
        history_date=datetime(2026, 9, 1, tzinfo=UTC),
        history_type="+",
        history_user=never,
    )

    migrate_accounts("0008_case_insensitive_user_email")

    assert set(User.objects.all()) == {recent, other}
    recent.refresh_from_db()
    assert recent.is_staff
    assert recent.allow_google_hd_bypass
    assert not recent.is_superuser
    assert recent.is_active
    assert set(recent.groups.all()) == {shared, extra}
    assert list(recent.user_permissions.all()) == [permission]
    entry.refresh_from_db()
    assert entry.user == recent
    history.refresh_from_db()
    assert history.history_user == recent
    assert not User.objects.get(email="OTHER@example.org").is_staff


def test_merging_does_not_reactivate_a_user(case_sensitive_emails):
    User.objects.create(email="Pat@example.org", is_active=False)
    User.objects.create(email="pat@example.org")

    migrate_accounts("0008_case_insensitive_user_email")

    assert not User.objects.get().is_active
