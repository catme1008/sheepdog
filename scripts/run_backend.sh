#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
# shellcheck disable=SC1091
source .venv/bin/activate
export DJANGO_SETTINGS_MODULE=config.settings
cd backend
HOST="${BIND_HOST:-127.0.0.1}"
PORT="${BIND_PORT:-8000}"
exec daphne -b "$HOST" -p "$PORT" config.asgi:application
