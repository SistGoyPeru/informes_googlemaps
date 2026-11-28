from django.core.management.base import BaseCommand, CommandError

from core.models import Client
from core.services import ingest, profile_dir


class Command(BaseCommand):
    help = "Actualiza desde la base de datos todas las reseñas de los clientes guardados."

    def add_arguments(self, parser):
        parser.add_argument("--client", type=int, help="Actualizar solo este cliente.")
        parser.add_argument("--full", action="store_true", help="Analizar todas las reseñas, no solo las nuevas.")

    def handle(self, *args, **options):
        clients = Client.objects.all()
        if options["client"]:
            clients = clients.filter(pk=options["client"])
            if not clients.exists():
                raise CommandError("Cliente no encontrado.")
        profile = profile_dir()
        if not profile:
            self.stdout.write(self.style.WARNING("Sin sesión: Google solo entregará 3 reseñas. Ejecuta maps_login."))
        for client in clients:
            try:
                updated = ingest(
                    client.resolved_url or client.source_url,
                    user_data_dir=profile,
                    client=client,
                    full=options["full"],
                )
            except Exception as error:
                self.stderr.write(f"{client.name}: {error}")
                continue
            self.stdout.write(
                self.style.SUCCESS(
                    f"{updated.name}: {updated.reviews.count()} reseñas guardadas "
                    f"de {updated.review_total} · vista limitada={updated.limited_view}"
                )
            )
