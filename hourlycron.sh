#!/bin/bash

set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"
source "${SCRIPT_DIR}/cron_reporting.sh"
start_cron_report hourlycron

NO_WORK_EXIT_CODE=3
log "START  uv run batchcheck.py"
if uv run batchcheck.py; then
    log "Hourly batch check detected completed batches; running batchfetch step"
else
    status=$?
    if [ "${status}" -eq "${NO_WORK_EXIT_CODE}" ]; then
        REPORT_RUN=0
        log "Hourly batch check found no completed batches; exiting quietly"
        exit 0
    fi
    log "FAILURE uv run batchcheck.py (exit ${status}, took $(( $(date +%s) - CRON_STARTED_AT ))s)"
    exit "${status}"
fi

run_step "uv run batchfetch.py" uv run batchfetch.py --show-costs
log "Hourly batch check fetched completed batches successfully"
