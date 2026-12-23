from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("blackbaud", "0005_historicalpreferredteacherexclusion_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="syncconfig",
            name="last_sync_time",
            field=models.DateTimeField(null=True),
        ),
    ]
