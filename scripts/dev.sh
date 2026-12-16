#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
# shellcheck disable=SC1091
source .venv/bin/activate

if [[ ! -f .env ]]; then
  cp .env.example .env
fi

cd backend
python manage.py migrate
cd "$ROOT"

# Optional local pause control in menu bar (best effort).
python - <<'PY' &
import os, sys
sys.path.insert(0, os.path.join(os.getcwd(), "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django
django.setup()
from desktop.tray import start_tray_if_possible
start_tray_if_possible()
import time
while True:
    time.sleep(3600)
PY
TRAY_PID=$!

cleanup() {
  kill "$TRAY_PID" 2>/dev/null || true
}
trap cleanup EXIT

./scripts/run_backend.sh &
BACKEND_PID=$!

cd frontend
npm run dev -- --host 127.0.0.1 --port 5173 &
FRONT_PID=$!

cleanup_all() {
  kill "$BACKEND_PID" "$FRONT_PID" "$TRAY_PID" 2>/dev/null || true
}
trap cleanup_all EXIT

wait
