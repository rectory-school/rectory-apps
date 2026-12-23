"""Tests for sync utilities"""

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group

from blackbaud.models import Teacher
from blackbaud.sync import _reconcile_teacher_group, encode_token

secret_encode_tests = [("asdf", "1234", "YXNkZjoxMjM0")]


@pytest.mark.parametrize("key,secret,expected", secret_encode_tests)
def test_secret_encode(key: str, secret: str, expected: str):
    actual = encode_token(key, secret)
    assert actual == expected


def _teacher(name: str, active: bool) -> Teacher:
    return Teacher.objects.create(
        sis_id=name,
        given_name=name,
        family_name="Teacher",
        email=f"{name}@example.org",
        active=active,
    )


@pytest.mark.django_db
def test_teacher_group_matches_emails_in_any_case():
    User = get_user_model()
    group = Group.objects.create(name="Teachers")
    user = User.objects.create(email="Current@Example.org")

    _reconcile_teacher_group([_teacher("current", active=True)], group)

    assert list(group.user_set.all()) == [user]
    assert User.objects.count() == 1


@pytest.mark.django_db
def test_teacher_group_only_has_active_teachers():
    """Departed teachers are removed, and accounts aren't created for them"""

    User = get_user_model()
    group = Group.objects.create(name="Teachers")
    departed_user = User.objects.create(email="departed@example.org")
    departed_user.groups.add(group)

    teachers = [
        _teacher("current", active=True),
        _teacher("departed", active=False),
        _teacher("departed-no-account", active=False),
    ]

    _reconcile_teacher_group(teachers, group)

    assert [user.email for user in group.user_set.all()] == ["current@example.org"]
    assert not User.objects.filter(email="departed-no-account@example.org").exists()


@pytest.mark.django_db
@pytest.mark.parametrize("email", ["", " ", "none", "pat@", "pat smith@example.org"])
def test_teachers_without_a_valid_email_get_no_account(email: str):
    """They don't stop the other teachers from getting theirs"""

    User = get_user_model()
    group = Group.objects.create(name="Teachers")
    # Made by an earlier sync, before emails were checked
    User.objects.create(email=email).groups.add(group)
    invalid = _teacher("invalid", active=True)
    invalid.email = email

    _reconcile_teacher_group([invalid, _teacher("current", active=True)], group)

    assert [user.email for user in group.user_set.all()] == ["current@example.org"]

    User.objects.filter(email=email).delete()
    _reconcile_teacher_group([invalid], group)

    assert not User.objects.filter(email=email).exists()
