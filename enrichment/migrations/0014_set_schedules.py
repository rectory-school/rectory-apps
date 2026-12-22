from datetime import time

from django.db import migrations
from django_safemigrate import Safe

DAYS = [
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
]

# (time, weekdays with Monday as 0) to the schedule of the same times
SCHEDULES = {
    (time(5), (1, 2, 4)): "tue_wed_fri_5am",
    (time(8), (1, 2)): "tue_wed_8am",
    (time(10), (0, 2, 4)): "mon_wed_fri_10am",
    (time(10), (0,)): "mon_10am",
    (time(14), (0,)): "mon_2pm",
}


def set_schedules(apps, schema_editor):
    EmailConfig = apps.get_model("enrichment", "EmailConfig")

    for config in EmailConfig.objects.all():
        weekdays = tuple(i for i, day in enumerate(DAYS) if getattr(config, day))
        schedule = SCHEDULES.get((config.time, weekdays))

        if schedule and config.timezone == "America/New_York":
            config.schedule = schedule
            config.save(update_fields=["schedule"])
        elif config.enabled:
            # Stop the deploy rather than silently stop sending an email
            raise ValueError(f"No schedule matches email config {config.pk}")


class Migration(migrations.Migration):
    safe = Safe.before_deploy

    dependencies = [("enrichment", "0013_emailconfig_schedule")]

    operations = [migrations.RunPython(set_schedules, migrations.RunPython.noop)]
