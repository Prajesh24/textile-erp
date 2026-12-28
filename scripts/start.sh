#!/bin/bash
# Starts the database, the backend (port 8000) and the website (port 3100). Safe to run twice.
source "$(dirname "$0")/_env.sh"
cd "$ROOT/backend"
PY=.venv/bin/python

$PY - <<PYEOF
import pgserver
pgserver.get_server("$PGDATA_DIR", cleanup_mode=None)
PYEOF
echo "database: running"

$PY manage.py migrate --noinput >"$LOGS/migrate.log" 2>&1 || { echo "migrate failed, see $LOGS/migrate.log"; exit 1; }

if ! curl -s -o /dev/null localhost:8000/api/auth/login/; then
  nohup $PY manage.py runserver 8000 --noreload >"$LOGS/backend.log" 2>&1 &
fi
cd "$ROOT/frontend"
if ! curl -s -o /dev/null localhost:3100/login; then
  [ -d .next ] || npm run build >"$LOGS/build.log" 2>&1
  nohup npx next start -p 3100 >"$LOGS/frontend.log" 2>&1 &
fi
for i in $(seq 1 30); do
  curl -s -o /dev/null localhost:3100/login && curl -s -o /dev/null localhost:8000/api/auth/login/ && break
  sleep 1
done
echo "open http://localhost:3100"
