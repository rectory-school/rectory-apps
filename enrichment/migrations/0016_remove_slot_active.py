from django.db import migrations
from django_safemigrate import Safe


class Migration(migrations.Migration):
    # The old code reads this column until the deploy finishes
    safe = Safe.after_deploy()

    dependencies = [
        ("enrichment", "0015_slot_active_db_default"),
    ]

    operations = [
        migrations.RemoveField(model_name="historicalslot", name="active"),
        migrations.RemoveField(model_name="slot", name="active"),
    ]
