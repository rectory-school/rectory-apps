"""Monkey patch the Django admin site to also allow a permission check

core/urls.py assigns this to admin.site.has_permission. The "Admin access" section
of Readme.md says why, and what the patch doesn't cover.
"""

from django.http import HttpRequest


def patched_has_permission(request: HttpRequest) -> bool:
    """
    Patched version of admin site has_permission,
    to allow for the accounts:admin_login permission
    """

    if request.user.is_active:
        if request.user.is_staff:
            return True

        if request.user.is_superuser:
            return True

        # This was my custom addition
        if request.user.has_perm("accounts.admin_login"):
            return True

    return False
