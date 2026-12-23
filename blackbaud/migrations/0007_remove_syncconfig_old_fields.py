from django.db import migrations
from django_safemigrate import Safe


class Migration(migrations.Migration):
    # The old code reads these columns until the deploy finishes
    safe = Safe.after_deploy()

    dependencies = [
        ("blackbaud", "0006_syncconfig_last_sync_time"),
    ]

    operations = [
        migrations.RemoveField(model_name="syncconfig", name="last_sync_attempt"),
        migrations.RemoveField(model_name="syncconfig", name="sync_asap"),
    ]
