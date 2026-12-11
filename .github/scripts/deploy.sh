#!/usr/bin/env bash

set -Eeuo pipefail

APP_DIR="/home/ampecportal/apps/tms"
PYTHON="/home/ampecportal/virtualenv/apps/tms/3.12/bin/python"

cd "$APP_DIR"

echo "Checking production configuration..."

test -f .env
test -x "$PYTHON"

echo "Installing dependencies..."

"$PYTHON" -m pip install -r requirements.txt
"$PYTHON" -m pip check

echo "Running Django checks..."

"$PYTHON" manage.py check
"$PYTHON" manage.py check --deploy --fail-level WARNING

echo "Checking migrations..."

"$PYTHON" manage.py makemigrations --check --dry-run

echo "Applying database migrations..."

"$PYTHON" manage.py migrate --noinput

echo "Collecting static files..."

"$PYTHON" manage.py collectstatic --noinput

echo "Restarting Passenger..."

mkdir -p tmp
touch tmp/restart.txt

echo "TMS deployment completed."