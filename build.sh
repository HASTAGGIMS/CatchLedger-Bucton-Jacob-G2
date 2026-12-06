#!/usr/bin/env bash
# Render's Build Command. Installs dependencies, collects static files, and
# applies migrations to the hosted Supabase/PostgreSQL database.
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --noinput
python manage.py migrate
