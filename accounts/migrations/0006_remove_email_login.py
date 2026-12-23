from django.db import migrations
from django_safemigrate import Safe


class Migration(migrations.Migration):
    # The old code reads these tables until the new code is live
    safe = Safe.after_deploy()

    dependencies = [
        ("accounts", "0005_loginconfiguration_temporarylogincode"),
    ]

    operations = [
        migrations.DeleteModel(name="LoginConfiguration"),
        migrations.DeleteModel(name="TemporaryLoginCode"),
    ]
