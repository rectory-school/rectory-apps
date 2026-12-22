from django.db import migrations, models
from django_safemigrate import Safe

CHOICES = [
    ("tue_wed_fri_5am", "Tuesday, Wednesday, Friday at 5:00"),
    ("tue_wed_8am", "Tuesday, Wednesday at 8:00"),
    ("mon_wed_fri_10am", "Monday, Wednesday, Friday at 10:00"),
    ("mon_10am", "Monday at 10:00"),
    ("mon_2pm", "Monday at 14:00"),
]


class Migration(migrations.Migration):
    safe = Safe.before_deploy

    dependencies = [("enrichment", "0012_alter_option_not_available_on_and_more")]

    operations = [
        migrations.AddField(
            model_name=model_name,
            name="schedule",
            field=models.CharField(choices=CHOICES, db_default="", max_length=16),
        )
        for model_name in ("emailconfig", "historicalemailconfig")
    ]
