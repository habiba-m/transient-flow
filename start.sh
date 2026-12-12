#!/usr/bin/env bash
# Start the three API servers and the web app. Ctrl-C stops everything.
set -e
cd "$(dirname "$0")"
trap 'kill 0' EXIT INT TERM
python3 -m uvicorn backend.flow_api:app --port 8002 &
python3 -m uvicorn backend.toy_api:app --port 8001 &
(cd backend && python3 -m uvicorn main:app --port 8000) &
npm run dev
