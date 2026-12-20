#!/bin/bash
# Serve the visualization locally at http://localhost:$PORT (default 8000).
# Runs serve.py: static site + PDF download API (saves into downloads/).
set -euo pipefail
cd "$(dirname "$0")"
PYTHON="${PYTHON:-/opt/miniconda3/bin/python3}"
if [ ! -x "$PYTHON" ]; then PYTHON="$(command -v python3)"; fi
export PORT="${PORT:-8000}"
export HOST="${HOST:-127.0.0.1}"
exec "$PYTHON" serve.py
