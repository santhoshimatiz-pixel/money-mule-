#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
if [ ! -f .venv/installed.txt ]; then
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
  echo ok > .venv/installed.txt
fi
(sleep 2; (xdg-open http://127.0.0.1:8010 || open http://127.0.0.1:8010) >/dev/null 2>&1) &
.venv/bin/python backend/app.py
