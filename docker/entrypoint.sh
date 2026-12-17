#!/bin/sh
set -e
# Apply migrations on start (also creates roles). Safe to run repeatedly.
python manage.py migrate --noinput
exec "$@"
