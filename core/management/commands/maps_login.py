from django.core.management.base import BaseCommand

from core import maps


class Command(BaseCommand):
    help = "Abre Chrome para iniciar sesión en Google Maps y guardar la sesión."

    def add_arguments(self, parser):
        parser.add_argument("--done-file", default=str(maps.PROFILE_DIR.parent / "login_done.txt"))

    def handle(self, *args, **options):
        profile = maps.login_to_maps(done_file=options["done_file"])
        self.stdout.write(self.style.SUCCESS(f"Sesión guardada en {profile}"))
