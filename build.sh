#!/usr/bin/env bash
set -o errexit

pip install -r requirements.txt
(playwright install chromium || true)
python manage.py collectstatic --noinput
python manage.py migrate --noinput
python manage.py bootstrap_demo
