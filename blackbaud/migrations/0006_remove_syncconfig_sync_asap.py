from django.db import migrations
from django_safemigrate import Safe


class Migration(migrations.Migration):
    # The old code reads this column until the deploy finishes
    safe = Safe.after_deploy()

    dependencies = [
        ("blackbaud", "0005_historicalpreferredteacherexclusion_and_more"),
    ]

    operations = [
        migrations.RemoveField(model_name="syncconfig", name="sync_asap"),
    ]
