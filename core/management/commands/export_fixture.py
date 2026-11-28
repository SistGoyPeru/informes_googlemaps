import io
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Exporta clientes y reseñas de tu PC a core/fixtures/demo.json para subirlos a GitHub."

    def add_arguments(self, parser):
        parser.add_argument(
            "--output",
            default=str(Path(__file__).resolve().parents[2] / "fixtures" / "demo.json"),
            help="Ruta del archivo JSON de salida.",
        )

    def handle(self, *args, **options):
        output = io.StringIO()
        call_command(
            "dumpdata",
            "core.Client",
            "core.Review",
            indent=2,
            natural_primary=True,
            stdout=output,
        )
        path = Path(options["output"])
        if not path.parent.exists():
            raise CommandError(f"No existe el directorio {path.parent}")
        path.write_text(output.getvalue(), encoding="utf-8")
        self.stdout.write(self.style.SUCCESS(f"Exportado: {path}"))
