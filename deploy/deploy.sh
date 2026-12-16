#!/bin/bash
# ── Deploy BlocWeather ────────────────────────────────────────────────────────
# Run on the server as the blocweather user whenever you want to update.
# Usage:  bash /opt/blocweather/deploy/deploy.sh
set -e

REPO=/opt/blocweather
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/config.sh"

echo "=== [1/7] Pull latest code ==="
cd "$REPO"
git pull

echo "=== [2/7] Apply report-viewer database migration ==="
export DATABASE_URL=$(grep "^DATABASE_URL=" "$REPO/.env" | cut -d= -f2-)
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 \
    -f "$REPO/backend/migrations/006_report_viewer_users.sql"

echo "=== [3/7] Apply pipeline-health database migration ==="
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 \
    -f "$REPO/backend/migrations/007_health_runs.sql"

echo "=== [4/7] Build backend ==="
cd "$REPO/backend"
source "$HOME/.cargo/env"
cargo build --release

echo "=== [5/7] Build frontend ==="
cd "$REPO/frontend"
npm ci
PUBLIC_API_URL="/api/v1" npm run build

echo "=== [6/7] Update ClimbCompare cron jobs ==="
"$REPO/deploy/install-climbcompare-cron.sh"

echo "=== [7/7] Restart services ==="
sudo systemctl restart blocweather-backend
sudo systemctl restart blocweather-frontend

echo ""
echo "=== Deployed! http://$SERVER_IP ==="
