#!/usr/bin/env bash
# Daily automated refresh script for us-market-tracker (cron / systemd-timer ready)
# Usage:
#   ./scripts/daily_refresh.sh
# Optional environment variables:
#   CF_PAGES_PROJECT=<name>   If set and wrangler is on PATH, deploys dist/ to Cloudflare Pages.
#   LOG_DIR=<dir>             Directory for lock file (default: <repo>/data).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

if [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
    PYTHON="$REPO_ROOT/.venv/bin/python"
else
    PYTHON="$(command -v python3)"
fi

LOG_DIR="${LOG_DIR:-$REPO_ROOT/data}"
mkdir -p "$LOG_DIR"
LOCK_FILE="$LOG_DIR/.refresh.lock"

timestamp() {
    date -u +"%Y-%m-%dT%H:%M:%SZ"
}

log() {
    printf '[%s] %s\n' "$(timestamp)" "$*"
}

# Prevent overlapping scheduled runs on SQLite
if command -v flock >/dev/null 2>&1; then
    exec 9>"$LOCK_FILE"
    if ! flock -n 9; then
        log "WARN: Another daily_refresh.sh instance holds $LOCK_FILE; exiting."
        exit 0
    fi
fi

log "INFO: Starting daily refresh in $REPO_ROOT using $PYTHON"

set +e
"$PYTHON" -m tracker update
STATUS=$?
set -e

case "$STATUS" in
    0)
        log "INFO: tracker update succeeded (exit 0); dist/ atomically updated."
        ;;
    3)
        log "WARN: tracker update completed with partial upstream fetch failure (exit 3)."
        ;;
    2)
        log "ERROR: tracker validate gate failed (exit 2); existing dist/ preserved untouched."
        exit 2
        ;;
    *)
        log "ERROR: tracker update failed unexpectedly (exit $STATUS); existing dist/ preserved."
        exit "$STATUS"
        ;;
esac

if [[ -n "${CF_PAGES_PROJECT:-}" ]]; then
    if command -v wrangler >/dev/null 2>&1; then
        log "INFO: Deploying dist/ to Cloudflare Pages project '$CF_PAGES_PROJECT'"
        wrangler pages deploy "$REPO_ROOT/dist" --project-name "$CF_PAGES_PROJECT"
        log "INFO: Cloudflare Pages deployment complete."
    else
        log "WARN: CF_PAGES_PROJECT is set, but 'wrangler' is not installed on PATH; skipping deploy."
    fi
fi

log "INFO: Daily refresh finished (status=$STATUS)."
exit "$STATUS"
