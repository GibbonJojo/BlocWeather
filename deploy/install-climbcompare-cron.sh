#!/usr/bin/env bash
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cron_file="$repo/deploy/climbcompare.cron.example"
begin="# BEGIN BLOCWEATHER CLIMBCOMPARE"
end="# END BLOCWEATHER CLIMBCOMPARE"

if [[ "$EUID" -eq 0 ]]; then
    echo "Run deploy.sh as the blocweather user; this installs that user's crontab." >&2
    exit 1
fi
if ! command -v crontab >/dev/null 2>&1; then
    echo "crontab is unavailable; install and enable the cron service first." >&2
    exit 1
fi
if [[ ! -x "$repo/tools/climbcompare/.venv/bin/python" ]]; then
    echo "ClimbCompare is not set up; run $repo/deploy/setup-climbcompare.sh first." >&2
    exit 1
fi

marker_counts="$(grep -Fxc "$begin" "$cron_file" || true)"
end_counts="$(grep -Fxc "$end" "$cron_file" || true)"
if [[ "$marker_counts" != 1 || "$end_counts" != 1 ]] || ! awk -v begin="$begin" -v end="$end" '
    $0 == begin { start = NR }
    $0 == end { finish = NR }
    END { exit !(start && finish && start < finish) }
' "$cron_file"; then
    echo "Invalid managed cron block in $cron_file" >&2
    exit 1
fi

current="$(crontab -l 2>/dev/null || true)"
current_begin_count="$(printf '%s\n' "$current" | grep -Fxc "$begin" || true)"
current_end_count="$(printf '%s\n' "$current" | grep -Fxc "$end" || true)"
if [[ "$current_begin_count" == 1 && "$current_end_count" == 1 ]] && awk -v begin="$begin" -v end="$end" '
    $0 == begin { start = NR }
    $0 == end { finish = NR }
    END { exit !(start && finish && start < finish) }
' <<<"$current"; then
    current="$(printf '%s\n' "$current" | awk -v begin="$begin" -v end="$end" '
        $0 == begin { inside = 1; next }
        $0 == end { inside = 0; next }
        !inside { print }
    ')"
elif [[ "$current_begin_count" != 0 || "$current_end_count" != 0 ]]; then
    echo "Existing BlocWeather ClimbCompare cron markers are incomplete or duplicated; crontab unchanged." >&2
    exit 1
fi

{
    if [[ -n "$current" ]]; then
        printf '%s\n' "$current"
    fi
    cat "$cron_file"
} | crontab -

echo "BlocWeather ClimbCompare cron jobs installed for $(id -un)."
