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

## La base de datos en Render

`render.yaml` crea una base **PostgreSQL** llamada `sistgoy-db` en la misma cuenta de Render. Render inyecta automáticamente la URL de conexión en la variable `DATABASE_URL` del servicio web, y `config/settings.py` la usa en lugar de SQLite.

Qué pasa en cada despliegue:

1. `python manage.py migrate --noinput` crea las tablas si no existen.
2. `python manage.py bootstrap_demo` carga `core/fixtures/demo.json` **solo si no hay ningún cliente**. No duplica datos en despliegues posteriores.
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

## Comandos locales para comprobar antes de subir

```bash
python manage.py check
python manage.py test
python manage.py collectstatic --noinput
```
