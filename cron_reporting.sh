timestamp() {
    date -u '+%Y-%m-%dT%H:%M:%SZ'
}

log() {
    printf '[%s] %s\n' "$(timestamp)" "$*"
}

start_cron_report() {
    CRON_JOB="$1"
    CRON_STARTED_AT="$(date +%s)"
    CRON_LOG_DIR="${SCRIPT_DIR}/logs"
    CRON_LOG_FILE="${CRON_LOG_DIR}/${CRON_JOB}_$(date +%Y%m%dT%H%M%S)-$$.log"
    REPORT_RUN=1

    (umask 077; mkdir -p "${CRON_LOG_DIR}"; : >"${CRON_LOG_FILE}")
    exec 3>&2
    exec >"${CRON_LOG_FILE}" 2>&1
    trap 'finish_cron_report "$?"' EXIT
    trap 'exit 129' HUP
    trap 'exit 130' INT
    trap 'exit 143' TERM
    ln -sfn "${CRON_LOG_FILE}" "${CRON_LOG_DIR}/${CRON_JOB}_latest.log"
    log "Host: $(hostname) | Working directory: ${SCRIPT_DIR}"
    log "Current git HEAD: $(git rev-parse HEAD)"
}

finish_cron_report() {
    local status="$1"
    trap - EXIT
    if (( REPORT_RUN )); then
        if ! python3 "${SCRIPT_DIR}/cron_slack.py" "${CRON_JOB}" "${CRON_STARTED_AT}" "${status}" "${CRON_LOG_FILE}"; then
            printf 'Tech Skills %s exited %s. Slack delivery failed. See %s on %s.\n' \
                "${CRON_JOB}" "${status}" "${CRON_LOG_FILE}" "$(hostname)" >&3
        fi
    fi
    exit "${status}"
}

run_step() {
    local description="$1"
    shift
    local start status
    start="$(date +%s)"
    log "START  ${description}"
    if "$@"; then
        log "SUCCESS ${description} (took $(( $(date +%s) - start ))s)"
    else
        status=$?
        log "FAILURE ${description} (exit ${status}, took $(( $(date +%s) - start ))s)"
        return "${status}"
    fi
}
