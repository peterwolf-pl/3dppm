#!/bin/bash
set -e
cd "$(dirname "$0")"
if [ ! -d .venv ]; then python3 -m venv .venv; fi
source .venv/bin/activate
if [ ! -f .venv/.3dppm-ready ]; then python -m pip install -r requirements.txt; touch .venv/.3dppm-ready; fi
export DYLD_FALLBACK_LIBRARY_PATH="/opt/homebrew/lib:/usr/local/lib:${DYLD_FALLBACK_LIBRARY_PATH:-}"
(sleep 2; open http://127.0.0.1:8765) &
python app.py
