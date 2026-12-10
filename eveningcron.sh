#!/bin/bash

set -euo pipefail
export PATH="$HOME/.local/bin:$PATH"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"
source "${SCRIPT_DIR}/cron_reporting.sh"
start_cron_report eveningcron

FAILED=0

run_step "uv run batchfetch.py --show-costs" uv run batchfetch.py --show-costs || FAILED=1
run_step "uv run fetch_prices_for_director_filings.py --stop-after 200" uv run fetch_prices_for_director_filings.py --stop-after 200 || FAILED=1
run_step "uv run board_stock_analysis.py" uv run board_stock_analysis.py || FAILED=1
if run_step "uv run boards_website_generator.py" uv run boards_website_generator.py; then
    run_step "rsync boards-website" rsync -a boards-website/ merah:/var/www/vhosts/boards.industrial-linguistics.com/htdocs/ || FAILED=1
else
    echo "Website publish skipped after generator failure; old output is not safe to upload."
    FAILED=1
fi

# Historical enrichment is bounded and never blocks the website build.
run_step "director equity backfill (10 filings)" uv run extract_director_equity.py --limit 10 || FAILED=1

weekday="$(date +%u)"
if [ "${weekday}" -eq 7 ]; then
    log "Sunday detected; generating and uploading database dump"
    if run_step "uv run make_minified_dump.py" uv run make_minified_dump.py &&
       run_step "gzip techskills.sql" gzip -9 -f techskills.sql; then
        run_step "rsync techskills.sql.gz" rsync -a techskills.sql.gz merah:/var/www/vhosts/datadumps.ifost.org.au/htdocs/tech-skills/techskills.sql.gz || FAILED=1
    else
        echo "Public archive upload skipped after export or compression failure."
        FAILED=1
    fi
else
    log "Weekday ${weekday}; skipping database dump"
fi

if [ "${FAILED}" -ne 0 ]; then
    log "Evening cron completed with errors"
    exit 1
fi

log "Evening cron completed successfully"

# Claude investigation of stuck filing problem - RESOLVED 2025-11-26
# The stuck filing problem has been resolved. The issue was:
# 1. URL mismatch in OpenAI batch requests (fixed Oct 10)
# 2. Workflow conflict between batchfetch.py and process_director_compensation.py
# 3. Added process_from_raw.py to handle any processing gaps
# Keeping this comment for historical reference. Remove this whole section after confirming
# the workflow runs smoothly for a few days.
# log "Running Claude to investigate stuck filing problem"
# claude --dangerously-skip-permissions --print "You are running at the end of eveningcron.sh to do daily work on understanding and fixing the stuck filing problem. The date is $(date). See STUCK_FILING_INVESTIGATION.md for context and progress notes."
