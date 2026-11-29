from django.core.management.base import BaseCommand

from core.models import Client
from core.views import _save_client_site


class Command(BaseCommand):
    help = "Genera una página web estática por cliente en media/web/<nombre>/index.html."

    def handle(self, *args, **options):
        clients = Client.objects.all().order_by("pk")
        if not clients.exists():
            self.stdout.write("No hay clientes para generar.")
            return
        for client in clients:
            folder = _save_client_site(client)
            self.stdout.write(self.style.SUCCESS(f"{client.name}: {folder / 'index.html'}"))
        self.stdout.write(
            self.style.SUCCESS(f"Generadas {clients.count()} páginas estáticas.")
        )
