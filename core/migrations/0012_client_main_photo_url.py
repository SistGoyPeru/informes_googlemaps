from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0011_clean_status_categories"),
    ]

    operations = [
        migrations.AddField(
            model_name="client",
            name="main_photo_url",
            field=models.TextField(blank=True, default=""),
        ),
    ]
