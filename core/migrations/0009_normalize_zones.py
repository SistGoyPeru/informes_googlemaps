import re

from django.db import migrations


POSTAL_CODE_RE = re.compile(r"\s+\d{4,6}(?:-\d{4})?\s*$")


def normalize_zones(apps, schema_editor):
    Client = apps.get_model("core", "Client")
    for client in Client.objects.exclude(zone=""):
        zone = re.sub(r"^\d{4,6}\s*", "", client.zone)
        zone = POSTAL_CODE_RE.sub("", zone).strip(" .,-")
        if zone and zone != client.zone:
            client.zone = zone
            client.save(update_fields=["zone"])


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0008_local_seo_fields"),
    ]

    operations = [
        migrations.RunPython(normalize_zones, migrations.RunPython.noop),
    ]
