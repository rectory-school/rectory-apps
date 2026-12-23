from importlib import import_module

import pytest
from django.apps import apps
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType

from accounts.models import User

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
