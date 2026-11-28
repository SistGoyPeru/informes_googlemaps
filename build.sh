#!/usr/bin/env bash
set -o errexit

pip install -r requirements.txt
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-/opt/render/.cache/ms-playwright}"
playwright install chromium
python manage.py collectstatic --noinput
python manage.py migrate --noinput
python manage.py bootstrap_demo
