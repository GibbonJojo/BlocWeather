#!/usr/bin/env bash
# Cron wrapper: run-climbcompare.sh <collect|condicaster|report|history-report|backup|status>
set -u
export PYTHONUNBUFFERED=1

job="${1:-}"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
project="$repo/tools/climbcompare"
data_dir="$repo/compare_data"
log_dir="$data_dir/logs"
health_dir="$data_dir/health"
health_log="$health_dir/collect-runs.tsv"
service_health_log="$health_dir/collect-services.tsv"
db="$data_dir/climbcompare.sqlite"
env_file="${CLIMBCOMPARE_ENV:-$HOME/.config/climbcompare.env}"
py="$project/.venv/bin/python"

if [[ -r "$env_file" ]]; then
    if [[ -n "$(find "$env_file" -perm /077 2>/dev/null)" ]]; then
        echo "warning: $env_file is readable by others; run: chmod 600 $env_file" >&2
    fi
    set -a
    # shellcheck disable=SC1090
    . "$env_file"
    set +a
fi

mkdir -p "$data_dir" "$log_dir" "$health_dir"

record_collect_health() {
    [[ "$job" == "collect" || "$job" == "condicaster" ]] || return 0
    local exit_code="$1"
    local run_output="${2:-}"
    local status="success"
    [[ "$exit_code" -eq 0 ]] || status="failure"
    local recorded_at
    recorded_at="$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)"

    if [[ "$job" == "collect" ]]; then
        {
            flock -x 8
            printf '%s\t%s\t%s\n' "$recorded_at" "$status" "$exit_code" >> "$health_log"
            tail -n 100 "$health_log" > "$health_log.tmp"
            mv -f "$health_log.tmp" "$health_log"
        } 8>"$health_log.lock"
    fi

    [[ -r "$run_output" ]] || return 0
    {
        flock -x 8
        while IFS= read -r line; do
            if [[ "$line" =~ ^([[:alnum:]_]+):[[:space:]]saved=([0-9]+)[[:space:]]skipped=([0-9]+)[[:space:]]errors=([0-9]+)$ ]]; then
                printf '%s\t%s\t%s\t%s\t%s\n' \
                    "$recorded_at" "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}" \
                    "${BASH_REMATCH[3]}" "${BASH_REMATCH[4]}" >> "$service_health_log"
            fi
        done < "$run_output"
        tail -n 1000 "$service_health_log" > "$service_health_log.tmp"
        mv -f "$service_health_log.tmp" "$service_health_log"
    } 8>"$service_health_log.lock"
}

if [[ ! -x "$py" ]]; then
    echo "ClimbCompare environment missing; run: $repo/deploy/setup-climbcompare.sh" >&2
    record_collect_health 69
    exit 69
fi

cd "$project" || exit 1

case "$job" in
    collect)
        cmd=("$py" -m climbcompare --db "$db" snapshot --source blocweather beta_rocks climbingweather climbit)
        ;;
    condicaster)
        cmd=("$py" -m climbcompare --db "$db" snapshot --source condicaster)
        ;;
    report|history-report|backup|status)
        cmd=()
        ;;
    *)
        echo "usage: $0 <collect|condicaster|report|history-report|backup|status>" >&2
        exit 64
        ;;
esac

log="$log_dir/$job-$(date -u +%Y-%m).log"
run_output="$log_dir/.$job-run-$$.log"
lock_file="$log_dir/$job.lock"
if [[ "$job" == "report" || "$job" == "history-report" ]]; then
    lock_file="$log_dir/reports.lock"
fi
if [[ -t 1 ]]; then
    echo "ClimbCompare output is also being saved to $log"
fi

run() {
    echo "== $(date -u +%FT%TZ) $job start"
    case "$job" in
        report)
            report_tmp="$data_dir/.report.html.tmp"
            history_tmp="$data_dir/.history-report.html.tmp"
            if "$py" -m climbcompare --db "$db" report --cdn --html "$report_tmp" &&
                "$py" -m climbcompare --db "$db" history-report --cdn --html "$history_tmp"; then
                mv -f "$report_tmp" "$data_dir/report.html" &&
                    mv -f "$history_tmp" "$data_dir/history-report.html"
                code=$?
            else
                code=$?
                rm -f "$report_tmp" "$history_tmp"
            fi
            ;;
        history-report)
            tmp="$data_dir/.history-report.html.tmp"
            if "$py" -m climbcompare --db "$db" history-report --cdn --html "$tmp"; then
                mv -f "$tmp" "$data_dir/history-report.html"
                code=$?
            else
                code=$?
                rm -f "$tmp"
            fi
            ;;
        backup)
            "$py" -m climbcompare --db "$db" backup --to "$data_dir/backups" --keep 14
            code=$?
            ;;
        status)
            "$py" -m climbcompare --db "$db" status
            code=$?
            ;;
        *)
            "${cmd[@]}"
            code=$?
            ;;
    esac
    echo "== $(date -u +%FT%TZ) $job exit $code"
    return "$code"
}

(
    if ! flock -n 9; then
        message="== $(date -u +%FT%TZ) $job skipped, previous run still active"
        if [[ -t 1 ]]; then
            printf '%s\n' "$message" | tee -a "$log"
        else
            printf '%s\n' "$message" >> "$log"
        fi
        exit 75
    fi
    : > "$run_output"
    if [[ -t 1 ]]; then
        run 2>&1 | tee -a "$log" "$run_output"
        code=${PIPESTATUS[0]}
    else
        run 2>&1 | tee -a "$log" "$run_output" >/dev/null
        code=${PIPESTATUS[0]}
    fi
    exit "$code"
) 9>"$lock_file"
code=$?

if [[ $code -eq 75 ]]; then
    rm -f "$run_output"
    exit 0
fi

record_collect_health "$code" "$run_output"
rm -f "$run_output"

if [[ $code -ne 0 ]]; then
    echo "ClimbCompare $job failed with exit $code; see $log" >&2
fi
exit "$code"
