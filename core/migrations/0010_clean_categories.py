import re

from django.db import migrations


BOGUS_CATEGORY_RE = re.compile(
    r"^(?:\d+\s+)?(?:rese(?:ña|ñas)|fotos?|opiniones?|estrellas?|valoraciones?)\b",
    re.IGNORECASE,
)
NAME_HINTS = (
    ("hamburgues", "Hamburguesería"),
    ("cevicheria", "Cevichería"),
    ("cevichería", "Cevichería"),
    ("polleria", "Pollería"),
    ("pollería", "Pollería"),
    ("restaurante", "Restaurante"),
    ("restaurant", "Restaurante"),
    ("bar", "Bar"),
)


def valid_category(value):
    text = re.sub(r"\s+", " ", value or "").strip()
    if not text or re.match(r"^\d", text) or BOGUS_CATEGORY_RE.match(text):
        return ""
    return text


def category_from_name(name):
    text = (name or "").casefold()
    for needle, label in NAME_HINTS:
        if needle in text:
            return label
    return ""


def clean_categories(apps, schema_editor):
    Client = apps.get_model("core", "Client")
    for client in Client.objects.all():
        categories = [valid_category(value) for value in (client.categories or [])]
        categories = [value for value in categories if value]
        category = valid_category(client.category)
        if not category and categories:
            category = categories[0]
        if not category:
            category = category_from_name(client.name)
        changed = False
        if client.category != category:
            client.category = category
            changed = True
        if client.categories != categories:
            client.categories = categories
            changed = True
        if changed:
            client.save(update_fields=["category", "categories"])


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0009_normalize_zones"),
    ]

    operations = [
        migrations.RunPython(clean_categories, migrations.RunPython.noop),
    ]
