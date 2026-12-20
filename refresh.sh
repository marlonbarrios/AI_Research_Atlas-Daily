#!/bin/bash
# Daily refresh: fetch recent arXiv papers, retag them, rebuild the site and
# publish it online. Safe to run from launchd/cron/OpenCode automations.
# Old day snapshots are kept. Set ATLAS_PUBLISH=0 to skip the online publish.
set -uo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-/opt/miniconda3/bin/python3}"
if [ ! -x "$PYTHON" ]; then PYTHON="$(command -v python3)"; fi
mkdir -p logs
LOG="logs/refresh.log"
PUBLISH="${ATLAS_PUBLISH:-1}"

run_refresh() {
  {
    echo "[$(date '+%Y-%m-%d %H:%M:%S %Z')] refresh started"
    "$PYTHON" fetch_arxiv.py && "$PYTHON" build_graph.py
    STATUS=$?
    if [ "$STATUS" -eq 0 ]; then
      echo "[$(date '+%Y-%m-%d %H:%M:%S %Z')] build finished OK"
      if [ "$PUBLISH" = "1" ]; then
        if [ -x ./publish.sh ]; then
          ./publish.sh
          STATUS=$?
        else
          echo "publish.sh is missing or not executable"
          STATUS=1
        fi
        if [ "$STATUS" -eq 0 ]; then
          echo "[$(date '+%Y-%m-%d %H:%M:%S %Z')] refresh finished OK (published online)"
        elif [ "$STATUS" -eq 2 ]; then
          STATUS=0
          echo "[$(date '+%Y-%m-%d %H:%M:%S %Z')] refresh finished OK (online publish skipped: not configured)"
        else
          echo "[$(date '+%Y-%m-%d %H:%M:%S %Z')] refresh finished locally, but publishing online FAILED"
        fi
      else
        echo "[$(date '+%Y-%m-%d %H:%M:%S %Z')] refresh finished OK (online publish skipped)"
      fi
    else
      echo "[$(date '+%Y-%m-%d %H:%M:%S %Z')] refresh FAILED (previous site left intact)"
    fi
    return "$STATUS"
  } >> "$LOG" 2>&1
}

run_refresh
STATUS=$?
tail -n 12 "$LOG"
exit "$STATUS"
