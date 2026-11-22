#!/bin/bash

set -euo pipefail

case "${1:-}" in
    opendirector_prices|board_research_ml) ;;
    *)
        echo "Usage: $0 {opendirector_prices|board_research_ml} [job arguments]" >&2
        exit 2
        ;;
esac
job="$1"
shift

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"
source "${SCRIPT_DIR}/cron_reporting.sh"
start_cron_report "${job}"

run_step "${job}" "${HOME}/jobs/${job}/${job}_cron.sh" "$@"
