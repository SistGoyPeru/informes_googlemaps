from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand

from core.models import Client


class Command(BaseCommand):
    help = "Carga los clientes y reseñas de ejemplo solo si la base está vacía."

    def handle(self, *args, **options):
        if Client.objects.exists():
            self.stdout.write("Ya hay clientes en la base; no se carga el ejemplo.")
            return
        fixture = Path(__file__).resolve().parents[2] / "fixtures" / "demo.json"
        if not fixture.exists():
            self.stdout.write("No existe core/fixtures/demo.json; se omite la carga.")
            return
        call_command("loaddata", str(fixture))
        self.stdout.write(self.style.SUCCESS("Datos de ejemplo cargados correctamente."))
