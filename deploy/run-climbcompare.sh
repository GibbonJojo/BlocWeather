#!/usr/bin/env bash
# Cron wrapper: run-climbcompare.sh <collect|condicaster|report|backup|status>
set -u

job="${1:-}"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
project="$repo/tools/climbcompare"
data_dir="$repo/compare_data"
log_dir="$data_dir/logs"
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

if [[ ! -x "$py" ]]; then
    echo "ClimbCompare environment missing; run: $repo/deploy/setup-climbcompare.sh" >&2
    exit 69
fi

mkdir -p "$data_dir" "$log_dir"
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
    flock -n 9 || {
        echo "== $(date -u +%FT%TZ) $job skipped, previous run still active" >> "$log"
        exit 0
    }
    run >> "$log" 2>&1
) 9>"$log_dir/$job.lock"
code=$?

if [[ $code -ne 0 ]]; then
    echo "ClimbCompare $job failed with exit $code; see $log" >&2
fi
exit "$code"
