#!/usr/bin/env bash
# Run locally: cp .env.example .env, put your key in it, then ./run_local.sh -> http://localhost:8080
set -a; [ -f .env ] && . ./.env; set +a
exec python3 -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8080}" --reload
