import json
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand

from core.models import Client


class Command(BaseCommand):
    help = "Sincroniza la base con core/fixtures/demo.json (lo que subiste a GitHub)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--fixture",
            default=str(Path(__file__).resolve().parents[2] / "fixtures" / "demo.json"),
            help="Ruta del fixture a sincronizar.",
        )

    def handle(self, *args, **options):
        fixture = Path(options["fixture"])
        if not fixture.exists():
            self.stdout.write("No existe el fixture; se omite la sincronización.")
            return

        with fixture.open(encoding="utf-8") as fh:
            data = json.load(fh)
        expected_pks = {
            obj["pk"] for obj in data if obj.get("model") == "core.client"
        }

        # Lo que no esté en GitHub no debe verse en Render.
        removed = Client.objects.exclude(pk__in=expected_pks).delete()[0]
        # loaddata es idempotente por pk: actualiza los existentes y crea los nuevos.
        call_command("loaddata", str(fixture))
        self.stdout.write(
            self.style.SUCCESS(
                f"Base sincronizada con GitHub. Clientes eliminados: {removed}."
            )
        )
