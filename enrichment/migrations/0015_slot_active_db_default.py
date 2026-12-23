from django.db import migrations, models


class Migration(migrations.Migration):
    """Lets the new code add slots before the next migration drops the column"""

    dependencies = [
        ("enrichment", "0014_option_suppress_emails"),
    ]

    operations = [
        migrations.AlterField(
            model_name="historicalslot",
            name="active",
            field=models.BooleanField(db_default=True, default=True),
        ),
        migrations.AlterField(
            model_name="slot",
            name="active",
            field=models.BooleanField(db_default=True, default=True),
        ),
    ]
