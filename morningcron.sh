#!/bin/bash

set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"
source "${SCRIPT_DIR}/cron_reporting.sh"
start_cron_report morningcron

FAILED=0

# We might as well use the latest version
run_step "git pull" git pull --ff-only -q || FAILED=1

export OPENAI_MAX_BATCH_PROMPT_TOKENS="${OPENAI_MAX_BATCH_PROMPT_TOKENS:-2000000}"

ASK_OPENAI_ARGS=(--stop-after 100)
if [ -n "${ASK_OPENAI_BULK_EXTRA_ARGS:-}" ]; then
    # shellcheck disable=SC2206
    ASK_OPENAI_ARGS+=( ${ASK_OPENAI_BULK_EXTRA_ARGS} )
fi

# This is the core of it
run_step "uv run ask_openai_bulk.py" uv run ask_openai_bulk.py "${ASK_OPENAI_ARGS[@]}" || FAILED=1

run_step "uv run extract_director_compensation.py" uv run extract_director_compensation.py --stop-after 100 || FAILED=1

# Because sector information fails pretty regularly, I often
# ask codex to populate the mistakes manually. Why I don't
# just get it to do everything is a mystery that past-me is
# holding back on
run_step "psql manual_sector_inserts.sql" psql -v ON_ERROR_STOP=1 -f manual_sector_inserts.sql || FAILED=1

# This fails pretty regularly for a lot of sectors
run_step "uv run fetch_all_sectors.py" uv run fetch_all_sectors.py --stop-after 500 || FAILED=1

if [ "${FAILED}" -ne 0 ]; then
    log "Morning cron completed with errors"
    exit 1
fi

log "Morning cron completed successfully"
