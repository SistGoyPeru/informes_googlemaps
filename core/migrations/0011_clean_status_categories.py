from django.db import migrations


STATUS_CATEGORIES = {
    "abre",
    "abre pronto",
    "cierra",
    "cierra pronto",
    "cerrado temporalmente",
}


def clean_status_categories(apps, schema_editor):
    Client = apps.get_model("core", "Client")
    for client in Client.objects.all():
        categories = [
            value for value in (client.categories or [])
            if value.strip().casefold() not in STATUS_CATEGORIES
        ]
        if client.categories != categories:
            client.categories = categories
            client.save(update_fields=["categories"])


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0010_clean_categories"),
    ]

    operations = [
        migrations.RunPython(clean_status_categories, migrations.RunPython.noop),
    ]
