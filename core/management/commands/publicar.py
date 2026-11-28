import subprocess
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Exporta tus clientes y los sube a GitHub para que Render los publique."

    def _run(self, args, root):
        result = subprocess.run(
            args, cwd=root, capture_output=True, text=True, encoding="utf-8"
        )
        if result.returncode:
            raise CommandError((result.stderr or result.stdout or "error").strip())
        if result.stdout.strip():
            self.stdout.write(result.stdout.strip())

    def handle(self, *args, **options):
        call_command("export_fixture", stdout=self.stdout)
        root = Path(__file__).resolve().parents[3]

        fixture = "core/fixtures/demo.json"
        self._run(["git", "add", fixture], root)
        staged = subprocess.run(
            ["git", "diff", "--cached", "--quiet", "--", fixture],
            cwd=root,
            capture_output=True,
        )
        if staged.returncode == 0:
            self.stdout.write("No hay cambios nuevos; nada que subir.")
            return

        self._run(
            ["git", "commit", "-m", "Actualizar clientes desde local", "--", fixture],
            root,
        )
        self._run(["git", "push", "origin", "main"], root)
        self.stdout.write(
            self.style.SUCCESS("Publicado. Render redesplegará automáticamente.")
        )
