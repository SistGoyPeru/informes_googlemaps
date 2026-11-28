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
3. Render detectará `render.yaml`. Revisa el nombre del servicio (`informes-googlemaps`) y pulsa **Apply**.
4. Espera a que termine el despliegue (5-10 min la primera vez).
5. Abre la URL que te da Render, por ejemplo:
   `https://informes-googlemaps.onrender.com`
6. Comprueba:
   - `/` → buscador con los clientes.
   - `/cliente/3/` → dashboard de La Quinta 615.
   - `/cliente/3/informe/general/` → PDF.

Si cambias el nombre del servicio, actualiza `ALLOWED_HOSTS` en `render.yaml` con la nueva URL antes de aplicar.

## Opción B: Crear el servicio a mano

1. **New → PostgreSQL** (plan Free). Crea la base, por ejemplo `sistgoy-db`.
2. **New → Web Service** y conecta el mismo repositorio de GitHub.
3. Configura:
   - **Runtime:** Python 3.11 (el repo incluye `runtime.txt`)
   - **Build Command:** `bash build.sh`
   - **Start Command:** `gunicorn config.wsgi:application --bind 0.0.0.0:$PORT`
4. En **Environment**, añade:

   | Variable | Valor |
   | --- | --- |
   | `PYTHON_VERSION` | `3.11.9` |
   | `DATABASE_URL` | La *Internal Database URL* de la base PostgreSQL creada |
   | `SECRET_KEY` | Genera una clave larga y aleatoria (ej. con `python -c "import secrets; print(secrets.token_urlsafe(50))"`) |
   | `DEBUG` | `0` |
   | `ALLOWED_HOSTS` | `tu-servicio.onrender.com` |

5. Pulsa **Create Web Service** y espera al despliegue.

## Flujo: analizar en tu PC y publicar en Render

1. **En tu PC** abre `http://127.0.0.1:8765/` y pega la URL del cliente. El análisis con Playwright funciona normalmente y guarda en tu SQLite local.
2. **Exporta** lo que hay en tu PC:
   ```bash
   python manage.py export_fixture
   ```
   Esto sobrescribe `core/fixtures/demo.json` con tus clientes y reseñas actuales.
3. **Sube a GitHub** con un solo comando:
   ```bash
   python manage.py publicar
   ```
   Ese comando exporta, hace `git add`, `commit` y `push`. Si no hay cambios, no hace nada.
4. Render redespliega solo. En el build, `bootstrap_demo` sincroniza la base PostgreSQL con ese archivo: actualiza los clientes existentes, crea los nuevos y **elimina los que ya no estén**. Por tanto, en internet solo se ven los clientes que subiste.

La exportación también es **automática**: cada vez que analizas un cliente o pulsas Actualizar en tu PC, se reescribe `core/fixtures/demo.json`. Tú solo ejecutas `python manage.py publicar` cuando quieras publicar. Si quieres desactivar la exportación automática, pon `AUTO_EXPORT_FIXTURE=0`.

En Render el análisis con URL nueva está desactivado (el plan Free no tiene memoria para Chromium), pero sí puedes ver fichas, filtros y PDFs de los clientes publicados.

## La base de datos en Render

`render.yaml` crea una base **PostgreSQL** llamada `sistgoy-db` en la misma cuenta de Render. Render inyecta automáticamente la URL de conexión en la variable `DATABASE_URL` del servicio web, y `config/settings.py` la usa en lugar de SQLite.

Qué pasa en cada despliegue:

1. `python manage.py migrate --noinput` crea las tablas si no existen.
2. `python manage.py bootstrap_demo` sincroniza la base con `core/fixtures/demo.json`: actualiza, crea y elimina clientes para que la web muestre exactamente lo que subiste a GitHub.
3. Arranca Gunicorn.

Los datos guardados en la base PostgreSQL **sobreviven a los redespliegues** (a diferencia de `db.sqlite3`, que es efímero).

Para ver o editar la base:
- En Render: entra a la base `sistgoy-db` → menú **Connect** → ahí están la *Internal Database URL* (para el servicio web) y la *External Database URL* (para tu PC con psql/pgAdmin).
- Desde tu PC, con la URL externa: `psql "postgres://..."` y consultas tipo `SELECT count(*) FROM core_client;`.

### Ojo con el plan Free de PostgreSQL

- La base Free **caduca a los 30 días** de creada. Después tienes 14 días de gracia para pasarla a un plan de pago; si no, Render la borra con todos sus datos.
- Solo 1 GB de almacenamiento y una base Free por workspace.
- **No tiene backups** automáticos. Para copiar tus datos, usa la URL externa con `pg_dump` o exporta con `python manage.py dumpdata`.
- Si vas a usar esto de verdad con clientes, cambia la base a un plan de pago (y el servicio web también, porque el Free se duerme).

## Datos de ejemplo

Si por algún motivo no se cargaron, puedes forzar la carga:
- En un servicio **de pago**, usa **Shell** y ejecuta `python manage.py bootstrap_demo`.
- En el plan **Free no hay Shell**: conecta con `psql` usando la *External Database URL* o cambia temporalmente el servicio a un plan de pago.

## Notas importantes

- El plan Free del **servicio web** se duerme tras ~15 min de inactividad; la primera visita puede tardar 30-60 s.
- `db.sqlite3`, `media/exports/` y `.env` están en `.gitignore`: no se suben a GitHub.
- Los PDF generados se guardan en `media/exports/`, que en Render es efímero. Se regeneran cada vez que abres la URL del informe.
- El scraping con Playwright necesita Chromium. El build lo instala; si falla por dependencias del sistema, el resto de la app (dashboard y PDF) sigue funcionando. Para scraping completo, usa un plan de pago o un Docker con `playwright install --with-deps chromium`.
- Después de cambiar código en GitHub, Render redespliega automáticamente.

## Scraping desactivado en Render (importante)

El plan Free no tiene memoria para lanzar Chromium dentro del worker de Gunicorn. Al pulsar **Actualizar**, el worker moría y Render devolvía **502**.

Por eso, cuando la app detecta `RENDER`, desactiva automáticamente el scraping:

- Se ocultan los botones **Buscar**, **Actualizar**, **Actualizar todos** y **ACTUALIZAR DATOS**.
- Si alguien llama a esas URLs directamente, se muestra un mensaje claro y no se lanza Chromium.
- El dashboard, los filtros y los PDF siguen funcionando con los datos guardados en PostgreSQL.

Para actualizar datos en Render:

1. Hazlo en local (`python manage.py sync_reviews`, `python manage.py sync_photos`) y vuelve a subir el fixture si hace falta; o
2. Usa un plan de pago con más memoria y añade la variable `ENABLE_SCRAPING=1` al servicio.

En local el scraping sigue activo por defecto. La variable `ENABLE_SCRAPING` permite forzar el comportamiento en cualquier entorno.

## Solución al error `502 Bad Gateway` tras Actualizar

Causa: falta de memoria al iniciar Chromium en el worker. Solución: lo descrito arriba (scraping desactivado en Render).

## Solución al error `Executable doesn't exist at .../chromium_headless_shell-1255/...`

Playwright intenta usar el *headless shell*, que a veces no se descarga en Render. Corregido de dos formas:

1. `core/maps.py` usa directamente el canal `chromium` cuando no hay Chrome del sistema, en vez del headless shell.
2. `build.sh` instala los navegadores en **`.playwright/` dentro del proyecto**, porque `/opt/render/.cache` no se incluye en el artifact de Render. `core/maps.py` apunta a esa misma carpeta en runtime cuando detecta `RENDER`. El directorio está en `.gitignore` para no subir cientos de MB a GitHub.

Tras hacer **Manual Deploy**, el log debe mostrar la descarga de Chromium. Si sigue fallando, abre **Shell** en Render y ejecuta `playwright install chromium` para ver el error real (permisos, red, etc.).

## Solución al error `value too long for type character varying(200)`

Aparece al cargar `core/fixtures/demo.json` en PostgreSQL. SQLite ignora `max_length`, pero PostgreSQL no: las URLs de Google Maps tienen hasta 472 caracteres y los campos `source_url`, `resolved_url`, `website_url`, `competitor_url` y `review_url` estaban limitados a 200/500.

Ya está corregido con la migración `0013_widen_urls` (campos ampliados a 2000). Además, `bootstrap_demo` ahora recarga el ejemplo si falta cualquiera de los 6 clientes demo, por si una carga anterior se interrumpió.

Solo tienes que hacer **Manual Deploy → Deploy latest commit**. No necesitas tocar la base a mano.

## Solución al error `no such table: core_review`

Significa que la app está usando **SQLite** (no PostgreSQL) y que además no se ejecutaron las migraciones. En el trace aparece `django/db/backends/sqlite3/base.py`.

Corrígelo así:

1. Crea la base **New → PostgreSQL** si aún no existe.
2. Copia su **Internal Database URL** y pégala en el entorno del Web Service como `DATABASE_URL`.
3. En **Build Command** pon `bash build.sh` (ese script ejecuta `migrate` y `bootstrap_demo`).
4. Añade `PYTHON_VERSION=3.11.9` si Render sigue usando Python 3.14.
5. Guarda y haz **Manual Deploy → Deploy latest commit**.

Con `DATABASE_URL` presente, `settings.py` usa PostgreSQL y no SQLite. Si falta esa variable en Render, el arranque ahora falla con un mensaje claro en vez de crear una base SQLite vacía.

## Solución al error `ModuleNotFoundError: No module named 'app'`

Eso significa que Render está ejecutando su comando por defecto `gunicorn app:app` en vez del `Start Command` del servicio (ocurre si creaste el Web Service a mano y no desde el Blueprint).

Ya está corregido en el repo con `app.py`, que expone la app de Django con el nombre que Render espera. Aun así, revisa en tu servicio:

1. **Settings → Build & Deploy → Build Command:** `bash build.sh`
2. **Settings → Build & Deploy → Start Command:**
   `gunicorn config.wsgi:application --bind 0.0.0.0:$PORT`
3. **Environment:** `PYTHON_VERSION=3.11.9`, `DEBUG=0`, `DATABASE_URL`, `SECRET_KEY` y `ALLOWED_HOSTS`.
4. Guarda y haz **Manual Deploy → Deploy latest commit**.

Si no quieres tocar el Start Command, puedes dejar `gunicorn app:app`: con `app.py` en el repo ya funciona. Pero **sí cambia el Build Command** a `bash build.sh` para que se ejecuten `collectstatic`, `migrate` y `bootstrap_demo`.

## Comandos locales para comprobar antes de subir

```bash
python manage.py check
python manage.py test
python manage.py collectstatic --noinput
```
