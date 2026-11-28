from django.core.management.base import BaseCommand, CommandError

from core import maps
from core.models import Client, Review
from core.services import profile_dir, scrape_lock


class Command(BaseCommand):
    help = "Sincroniza el número de fotos de las reseñas guardadas sin volver a descargar sus textos."

    def add_arguments(self, parser):
        parser.add_argument("--client", type=int, help="Sincronizar solo este cliente.")
        parser.add_argument("--headless", action="store_true", help="Abrir Chrome sin interfaz.")

    def handle(self, *args, **options):
        clients = Client.objects.all()
        if options["client"]:
            clients = clients.filter(pk=options["client"])
            if not clients.exists():
                raise CommandError("Cliente no encontrado.")
        profile = profile_dir()
        with scrape_lock():
            for client in clients:
                try:
                    counts = maps.scrape_photo_counts(
                        client.resolved_url or client.source_url,
                        headless=options["headless"],
                        user_data_dir=profile,
                        known_ids=list(client.reviews.values_list("review_id", flat=True)),
                    )
                except Exception as error:
                    self.stderr.write(f"{client.name}: {error}")
                    continue
                rows = list(Review.objects.filter(client=client))
                for review in rows:
                    review.photo_count = counts.get(review.review_id, review.photo_count or 0)
                Review.objects.bulk_update(rows, ["photo_count"])
                self.stdout.write(
                    self.style.SUCCESS(
                        f"{client.name}: {len(counts)} reseñas leídas · "
                        f"{sum(1 for row in rows if row.photo_count)} con foto"
                    )
                )
