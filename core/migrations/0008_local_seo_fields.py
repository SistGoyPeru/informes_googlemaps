from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0007_client_photo_total"),
    ]

    operations = [
        migrations.AddField(
            model_name="client",
            name="categories",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="client",
            name="description",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="client",
            name="attributes",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="client",
            name="last_post_date",
            field=models.DateField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="client",
            name="website_url",
            field=models.URLField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="client",
            name="website_check",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="client",
            name="competitor_url",
            field=models.URLField(blank=True, default=""),
        ),
        migrations.AddField(
            model_name="client",
            name="competitor_category",
            field=models.CharField(blank=True, max_length=255),
        ),
    ]
