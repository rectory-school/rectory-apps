from django.db import migrations
from django.db.models import Q
from django_safemigrate import Safe


def replace_admin_login_with_is_staff(apps, schema_editor):
    """Make staff of everyone who could reach the admin, then drop admin_login"""

    User = apps.get_model("accounts", "User")
    Permission = apps.get_model("auth", "Permission")

    admin_login = Permission.objects.filter(
        content_type__app_label="accounts", codename="admin_login"
    )
    had_access = User.objects.filter(
        Q(is_superuser=True)
        | Q(user_permissions__in=admin_login)
        | Q(groups__permissions__in=admin_login)
    )

    User.objects.filter(pk__in=had_access.values("pk")).update(is_staff=True)

    # Removing it from the model's options leaves the row and its grants behind
    admin_login.delete()


class Migration(migrations.Migration):
    # The old code lets staff in, so this works before the deploy
    safe = Safe.before_deploy

    dependencies = [
        ("accounts", "0006_remove_email_login"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        # Irreversible in effect: there's no record of who was already staff
        migrations.RunPython(
            replace_admin_login_with_is_staff, migrations.RunPython.noop
        ),
        migrations.AlterModelOptions(
            name="user",
            options={"verbose_name": "user", "verbose_name_plural": "users"},
        ),
    ]
