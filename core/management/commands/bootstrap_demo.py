import json
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand

from core.models import Client


class Command(BaseCommand):
    help = "Carga los clientes y reseñas de ejemplo si falta alguno de los clientes demo."

    def handle(self, *args, **options):
        fixture = Path(__file__).resolve().parents[2] / "fixtures" / "demo.json"
        if not fixture.exists():
            self.stdout.write("No existe core/fixtures/demo.json; se omite la carga.")
            return

        with fixture.open(encoding="utf-8") as fh:
            data = json.load(fh)
        expected_pks = {
            obj["pk"] for obj in data if obj.get("model") == "core.client"
        }
        missing = [
            pk for pk in expected_pks if not Client.objects.filter(pk=pk).exists()
        ]
        if not missing:
            self.stdout.write("Los clientes de ejemplo ya están; no se recarga.")
            return

        # loaddata es idempotente por pk: actualiza los que existen y crea los que faltan.
        call_command("loaddata", str(fixture))
        self.stdout.write(
            self.style.SUCCESS(
                f"Datos de ejemplo cargados ({len(missing)} clientes nuevos)."
            )
        )
