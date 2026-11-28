# Cómo subir SistGoy Seo Maps a Render

Repositorio: https://github.com/SistGoyPeru/informes_googlemaps

La aplicación ya está preparada para Render:
- `requirements.txt` incluye gunicorn, whitenoise, dj-database-url y psycopg2-binary.
- `config/settings.py` lee `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS` y `DATABASE_URL` desde variables de entorno.
- `render.yaml` crea la base PostgreSQL y el servicio web automáticamente.
- `core/fixtures/demo.json` + `bootstrap_demo` cargan los clientes y reseñas la primera vez.

## Opción A: Blueprint (la más fácil)

1. Entra en https://dashboard.render.com y pulsa **New → Blueprint**.
2. Conecta tu cuenta de GitHub y elige el repositorio `informes_googlemaps`.
3. Render detectará `render.yaml`. Revisa el nombre del servicio (`sistgoy-seo-maps`) y pulsa **Apply**.
4. Espera a que termine el despliegue (5-10 min la primera vez).
5. Abre la URL que te da Render, por ejemplo:
   `https://sistgoy-seo-maps.onrender.com`
6. Comprueba:
   - `/` → buscador con los clientes.
   - `/cliente/3/` → dashboard de La Quinta 615.
   - `/cliente/3/informe/general/` → PDF.

Si cambias el nombre del servicio, actualiza `ALLOWED_HOSTS` en `render.yaml` con la nueva URL antes de aplicar.

## Opción B: Crear el servicio a mano

1. **New → PostgreSQL** (plan Free). Crea la base, por ejemplo `sistgoy-db`.
2. **New → Web Service** y conecta el mismo repositorio de GitHub.
3. Configura:
   - **Runtime:** Python 3.11
   - **Build Command:**
     `pip install -r requirements.txt && (playwright install chromium || true) && python manage.py collectstatic --noinput`
   - **Start Command:**
     `python manage.py migrate --noinput && python manage.py bootstrap_demo && gunicorn config.wsgi:application --bind 0.0.0.0:$PORT`
4. En **Environment**, añade:

   | Variable | Valor |
   | --- | --- |
   | `DATABASE_URL` | La *Internal Database URL* de la base PostgreSQL creada |
   | `SECRET_KEY` | Genera una clave larga y aleatoria (ej. con `python -c "import secrets; print(secrets.token_urlsafe(50))"`) |
   | `DEBUG` | `0` |
   | `ALLOWED_HOSTS` | `tu-servicio.onrender.com` |

5. Pulsa **Create Web Service** y espera al despliegue.

## Datos de ejemplo

`bootstrap_demo` se ejecuta en cada arranque, pero **solo carga los datos si no hay ningún cliente**. No duplica información en despliegues posteriores.

Si por algún motivo no se cargaron, abre **Shell** en Render y ejecuta:

```bash
python manage.py bootstrap_demo
```

## Notas importantes

- El plan Free **se duerme** tras ~15 min de inactividad; la primera visita puede tardar 30-60 s.
- `db.sqlite3`, `media/exports/` y `.env` están en `.gitignore`: no se suben a GitHub.
- Los PDF generados se guardan en `media/exports/`, que en Render es efímero. Se regeneran cada vez que abres la URL del informe.
- El scraping con Playwright necesita Chromium. El build lo instala; si falla por dependencias del sistema, el resto de la app (dashboard y PDF) sigue funcionando. Para scraping completo, usa un plan de pago o un Docker con `playwright install --with-deps chromium`.
- Después de cambiar código en GitHub, Render redespliega automáticamente.

## Comandos locales para comprobar antes de subir

```bash
python manage.py check
python manage.py test
python manage.py collectstatic --noinput
```
