#!/usr/bin/env bash
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
project="$repo/tools/climbcompare"
venv="$project/.venv"

uv venv "$venv"
uv pip install --python "$venv/bin/python" -e "$project[viz]"
mkdir -p "$repo/compare_data"

echo "ClimbCompare installed. Runtime data: $repo/compare_data"
