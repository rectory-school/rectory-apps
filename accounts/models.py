"""Models for accounts"""

from typing import Any, ClassVar

from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.db.models import QuerySet, Value
from django.db.models.functions import Upper
from django.utils.translation import gettext_lazy as _


class UserManager(BaseUserManager["User"]):
    """Define a model manager for User model with no username field."""

    use_in_migrations = True

    def get_by_natural_key(self, username: str | None) -> User:
        """Find the user for a login, whatever case they typed their email in"""

        return self.with_email(username).get()

    def with_email(self, email: str | None) -> QuerySet[User]:
        """The user with an email, in any case. There is at most one.

        This is used rather than iexact so that it is sure to compare emails as the
        unique constraint does. How iexact does it is up to Django.
        """

        return self.alias(email_upper=Upper("email")).filter(
            email_upper=Upper(Value(email))
        )

    def _create_user(
        self, email: str, password: str | None, **extra_fields: Any
    ) -> User:
        """Create and save a User with the given email and password."""

        if not email:
            raise ValueError("The given email must be set")

        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(
        self, email: str, password: str | None = None, **extra_fields: Any
    ) -> User:
        """Create and save a regular User with the given email and password."""

        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(
        self, email: str, password: str | None, **extra_fields: Any
    ) -> User:
        """Create and save a SuperUser with the given email and password."""

        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")

        return self._create_user(email, password, **extra_fields)


class User(AbstractUser):
    """User model."""

    # Django's documented way to remove a field, which the types don't allow for
    username = None  # type: ignore[assignment]
    email = models.EmailField(_("email address"), unique=True)
    allow_google_hd_bypass = models.BooleanField(
        default=False,
        help_text="Allow Google login even if the user isn't in an allowed domain",
        verbose_name="Allow off-workspace Google login",
    )

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: ClassVar[list[str]] = []

    objects: ClassVar[UserManager] = UserManager()  # type: ignore[assignment]

    # Missing from the stubs
    class Meta(AbstractUser.Meta):  # type: ignore[name-defined]
        constraints = [
            models.UniqueConstraint(
                # UserManager.with_email has to use the same function
                Upper("email"),
                name="accounts_user_email_ci_unique",
                violation_error_message=_(
                    "User with this Email address already exists."
                ),
            )
        ]

    def __str__(self) -> str:
        if self.first_name and self.last_name:
            return f"{self.first_name} {self.last_name}"

        return self.email
