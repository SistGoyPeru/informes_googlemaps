from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils.text import slugify

from core.models import Client
from core.reports import build_pdf_report
from core.views import REPORT_KINDS, build_report_payload


class Command(BaseCommand):
    help = "Genera los informes PDF general, anual y mensual de los clientes."

    def add_arguments(self, parser):
        parser.add_argument("--client", type=int, help="Generar solo este cliente.")
        parser.add_argument("--anio", type=int, help="Año del informe anual o mensual.")
        parser.add_argument("--mes", type=int, help="Mes del informe mensual.")

    def handle(self, *args, **options):
        clients = Client.objects.all()
        if options["client"]:
            clients = clients.filter(pk=options["client"])
            if not clients.exists():
                raise CommandError("Cliente no encontrado.")

        output_dir = settings.BASE_DIR / "media" / "exports"
        output_dir.mkdir(parents=True, exist_ok=True)
        for client in clients:
            for kind in sorted(REPORT_KINDS):
                payload = build_report_payload(client, kind, options["anio"], options["mes"])
                path = output_dir / f"informe_{kind}_{client.pk}_{slugify(client.name) or 'cliente'}.pdf"
                path.write_bytes(build_pdf_report(payload))
                self.stdout.write(str(path))
