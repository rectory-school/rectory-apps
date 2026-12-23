from django.contrib.postgres.operations import CreateCollation
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0007_replace_admin_login_with_is_staff"),
    ]

    operations = [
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
