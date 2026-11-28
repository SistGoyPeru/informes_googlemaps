"""Compatibilidad con el comando por defecto de Render: gunicorn app:app."""

from config.wsgi import application as app
