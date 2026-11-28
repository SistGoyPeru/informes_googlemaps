import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parents[1]

SECRET_KEY = os.environ.get(
    "SECRET_KEY", "django-insecure-3d-dashboard-local-development-only"
)
DEBUG = os.environ.get("DEBUG", "1") == "1"
ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get(
        "ALLOWED_HOSTS", "127.0.0.1,localhost,testserver"
    ).split(",")
    if host.strip()
]
RENDER_EXTERNAL_HOSTNAME = os.environ.get("RENDER_EXTERNAL_HOSTNAME")
if RENDER_EXTERNAL_HOSTNAME and RENDER_EXTERNAL_HOSTNAME not in ALLOWED_HOSTS:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)
CSRF_TRUSTED_ORIGINS = (
    [f"https://{RENDER_EXTERNAL_HOSTNAME}"] if RENDER_EXTERNAL_HOSTNAME else []
)
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "django.contrib.messages",
    "core",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.messages.context_processors.messages",
                "config.context_processors.brand",
            ]
        },
    }
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASE_URL = os.environ.get("DATABASE_URL")
if os.environ.get("RENDER") and not DATABASE_URL:
    raise ImproperlyConfigured(
        "Falta la variable DATABASE_URL en Render. Crea una base PostgreSQL "
        "y copia su Internal Database URL en el entorno del servicio."
    )
if DATABASE_URL:
    DATABASES = {"default": dj_database_url.parse(DATABASE_URL, conn_max_age=600)}
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

LANGUAGE_CODE = "es-es"
TIME_ZONE = "Europe/Madrid"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}
# En Render el plan Free no tiene memoria para lanzar Chromium dentro del
# worker. El scraping se desactiva por defecto allí y se hace con comandos.
ENABLE_SCRAPING = os.environ.get(
    "ENABLE_SCRAPING", "0" if os.environ.get("RENDER") else "1"
) == "1"
AUTO_EXPORT_FIXTURE = os.environ.get("AUTO_EXPORT_FIXTURE", "1") == "1"
AUTO_PUSH_GITHUB = os.environ.get("AUTO_PUSH_GITHUB", "1") == "1"

BRAND_NAME = "SistGoy Seo Maps"
BRAND_TAGLINE = "Consultoría de posicionamiento local en Google Maps"
BRAND_CTA = "Escríbeme y recibe el plan mensual para posicionar tu ficha"
BRAND_WHATSAPP = "+34624592398"
BRAND_EMAIL = "alexgoyzueta2018@gmail.com"
BRAND_WHATSAPPS_MESSAGE = (
    "Hola, vengo del informe de SistGoy Seo Maps. Quiero que reviséis mi ficha "
    "y me enviéis el plan de 30 días para mejorar reseñas, fotos y posicionamiento."
)
BRAND_PRICE_ONETIME = 39
BRAND_PRICE_MONTHLY = 99
BRAND_PRICE_GROWTH = 179
BRAND_PRICE_NOTE = "Primera revisión sin coste · Sin permanencia"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
