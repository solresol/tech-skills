#!/bin/bash

set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"
source "${SCRIPT_DIR}/cron_reporting.sh"
start_cron_report filingscron

run_step "uv run refresh_edgar_filings.py" uv run refresh_edgar_filings.py "$@"
