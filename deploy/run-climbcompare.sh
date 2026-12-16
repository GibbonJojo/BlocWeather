#!/usr/bin/env bash
# Cron wrapper: run-climbcompare.sh <collect|condicaster|report|backup|status>
set -u
export PYTHONUNBUFFERED=1

job="${1:-}"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
project="$repo/tools/climbcompare"
data_dir="$repo/compare_data"
log_dir="$data_dir/logs"
health_dir="$data_dir/health"
health_log="$health_dir/collect-runs.tsv"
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
    [[ "$job" == "collect" ]] || return 0
    local exit_code="$1"
    local status="success"
    [[ "$exit_code" -eq 0 ]] || status="failure"
    {
        flock -x 8
        printf '%s\t%s\t%s\n' "$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)" "$status" "$exit_code" >> "$health_log"
        tail -n 100 "$health_log" > "$health_log.tmp"
        mv -f "$health_log.tmp" "$health_log"
    } 8>"$health_log.lock"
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
    report|backup|status)
        cmd=()
        ;;
    *)
        echo "usage: $0 <collect|condicaster|report|backup|status>" >&2
        exit 64
        ;;
esac

log="$log_dir/$job-$(date -u +%Y-%m).log"
if [[ -t 1 ]]; then
    echo "ClimbCompare output is also being saved to $log"
fi

run() {
    echo "== $(date -u +%FT%TZ) $job start"
    case "$job" in
        report)
            tmp="$data_dir/.report.html.tmp"
            "$py" -m climbcompare --db "$db" report --cdn --html "$tmp" &&
                mv -f "$tmp" "$data_dir/report.html"
            code=$?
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
    if [[ -t 1 ]]; then
        run 2>&1 | tee -a "$log"
        code=${PIPESTATUS[0]}
    else
        run >> "$log" 2>&1
        code=$?
    fi
    exit "$code"
) 9>"$log_dir/$job.lock"
code=$?

if [[ $code -eq 75 ]]; then
    exit 0
fi

record_collect_health "$code"

if [[ $code -ne 0 ]]; then
    echo "ClimbCompare $job failed with exit $code; see $log" >&2
fi
exit "$code"
