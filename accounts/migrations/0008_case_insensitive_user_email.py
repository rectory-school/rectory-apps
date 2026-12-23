from django.contrib.postgres.operations import CreateCollation
from django.db import migrations, models
from django.db.models import Count, F
from django.db.models.functions import Lower


def merge_duplicate_users(apps, schema_editor):
    """Merge users whose emails differ only by case, which will now be the same

    The one who logged in last is kept, and gains whatever the others could do.
    """

    User = apps.get_model("accounts", "User")
    users = User.objects.annotate(email_lower=Lower("email"))
    duplicated = (
        users.values("email_lower").annotate(n=Count("pk")).filter(n__gt=1).order_by()
    )

    for email in list(duplicated.values_list("email_lower", flat=True)):
        keep, *duplicates = users.filter(email_lower=email).order_by(
            F("last_login").desc(nulls_last=True), "pk"
        )

        for duplicate in duplicates:
            merge_user(keep, duplicate)


def merge_user(keep, duplicate):
    keep.is_staff |= duplicate.is_staff
    keep.is_superuser |= duplicate.is_superuser
    keep.allow_google_hd_bypass |= duplicate.allow_google_hd_bypass
    # Someone may have been shut out on purpose, so don't let them back in
    keep.is_active &= duplicate.is_active
    keep.save()

    keep.groups.add(*duplicate.groups.all())
    keep.user_permissions.add(*duplicate.user_permissions.all())

    # Everything else that points to a user, which is the admin log and the history
    for relation in duplicate._meta.get_fields(include_hidden=True):
        if relation.one_to_many and not relation.related_model._meta.auto_created:
            name = relation.field.name
            relation.related_model._base_manager.filter(**{name: duplicate}).update(
                **{name: keep}
            )

    duplicate.delete()


def check_constraints_now(apps, schema_editor):
    """Postgres won't alter a table while it has foreign keys left to check"""

    if schema_editor.connection.vendor == "postgresql":
        schema_editor.execute("SET CONSTRAINTS ALL IMMEDIATE")


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0007_replace_admin_login_with_is_staff"),
        # The models that point to a user, so that merging users can update them
        ("admin", "0001_initial"),
        ("blackbaud", "0005_historicalpreferredteacherexclusion_and_more"),
        ("enrichment", "0008_emailconfig_historicalemailconfig_relatedaddress"),
    ]

    operations = [
        migrations.RunPython(merge_duplicate_users, migrations.RunPython.noop),
        migrations.RunPython(check_constraints_now, migrations.RunPython.noop),
        # Only does anything on Postgres. Level 2 ignores case, but not accents.
        CreateCollation(
            "nocase", provider="icu", locale="und-u-ks-level2", deterministic=False
        ),
        # Being unique gives the column an index for LIKE, which can't have this
        # collation. Django only drops it when the column stops being unique.
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.EmailField(max_length=254, verbose_name="email address"),
        ),
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.EmailField(
                db_collation="nocase",
                max_length=254,
                unique=True,
                verbose_name="email address",
            ),
        ),
    ]
