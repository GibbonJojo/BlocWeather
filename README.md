# BlocWeather 🧗‍♂️⛅

A specialized weather application for climbers and boulderers, providing rock-specific conditions including surface temperature calculations and dryness indicators.

## 🌟 Features

- **Physics-based rock surface temperature** using solar radiation and thermodynamics
- **Dry rock indicator** (green/orange/red) based on precipitation, humidity, and drying rate
- **Interactive map** with color-coded climbing spots
- **Historical + forecast data** (5 days past, 5 days future)
- **Daily weather digest cards** with expandable hourly details
- **Friction quality assessment** for optimal climbing conditions

## 🛠️ Tech Stack

- **Backend**: Rust + Axum
- **Frontend**: SvelteKit
- **Database**: PostgreSQL + PostGIS + TimescaleDB
- **Caching**: Redis
- **Maps**: Leaflet + OpenStreetMap
- **Weather Data**: Open-Meteo API

## 📋 Prerequisites

Before you begin, ensure you have the following installed:

### 1. Rust
```bash
# Windows (using rustup)
# Download and run: https://rustup.rs/

# Verify installation
rustc --version
cargo --version
```

### 2. Node.js & npm (✅ Already installed)
```bash
node --version  # Should show v18+ or v20+
npm --version
```

### 3. PostgreSQL with PostGIS

**Option A: Using Docker (Recommended for development)**
```bash
# Install Docker Desktop for Windows: https://www.docker.com/products/docker-desktop

# Run PostgreSQL with PostGIS
docker run -d \
  --name blocweather-postgres \
  -e POSTGRES_USER=blocweather \
  -e POSTGRES_PASSWORD=blocweather \
  -e POSTGRES_DB=blocweather \
  -p 5432:5432 \
  -v blocweather-pgdata:/var/lib/postgresql/data \
  postgis/postgis:16-3.5

# Enable PostGIS in the database
docker exec -it blocweather-postgres psql -U blocweather -d blocweather -c "CREATE EXTENSION IF NOT EXISTS postgis;"
```

**Option B: Manual Installation on Windows**
```bash
# 1. Download and install PostgreSQL: https://www.postgresql.org/download/windows/
# 2. Download and install PostGIS: https://postgis.net/install/
# 3. Download and install TimescaleDB: https://docs.timescale.com/install/latest/installation-windows/
```

### 4. Redis

**Option A: Using Docker (Recommended)**
```bash
docker run -d --name blocweather-redis -p 6379:6379 redis:latest
```

**Option B: Manual Installation**
```bash
# Windows: Use Memurai (Redis-compatible)
# Download: https://www.memurai.com/
```

## 🚀 Quick Start

### 1. Clone and Setup

```bash
cd c:\Users\Jojo\Documents\dev\blocweather

# Backend setup
cd backend
copy .env.example .env
# Edit .env with your database credentials

# Frontend setup
cd ../frontend
copy .env.example .env
npm install
```

### 2. Database Setup

```bash
# Install sqlx-cli for migrations
cargo install sqlx-cli --no-default-features --features rustls,postgres

# Run migrations
cd backend
sqlx database create
sqlx migrate run
```

### 3. Run Development Servers

**Terminal 1 - Backend:**
```bash
cd backend
cargo run
```

**Terminal 2 - Frontend:**
```bash
cd frontend
npm run dev
```

Visit:
- Frontend: http://localhost:5173
- Backend API: http://localhost:3000
- Health check: http://localhost:3000/health

### Local Insights setup

The Insights page uses the same local PostgreSQL database as BlocWeather. `sqlx migrate run` applies the report-viewer migration along with the rest of the schema. Set a private `JWT_SECRET` in `backend/.env` before starting the backend (for example, generate one with `openssl rand -hex 32`).

After both servers are running, open a new terminal at the repository root:

1. Create your local admin login with `cd backend && cargo run --example create_admin -- <username> <password>`, then sign in at http://localhost:5173/admin.
2. In **Report access**, create an individual read-only account. That account can sign in at http://localhost:5173/insights and cannot use admin APIs.
3. To display ClimbCompare analysis locally, set it up and generate a report:

   ```bash
   # Requires Python 3.11+ and uv
   bash deploy/setup-climbcompare.sh
   ./deploy/run-climbcompare.sh collect
   ./deploy/run-climbcompare.sh report
   ```

   The Insights page provides both `compare_data/report.html` (latest snapshot) and
   `compare_data/history-report.html` (all stored forecast history). Cron is only needed if you want automatic local updates.

## 📁 Project Structure

```
blocweather/
├── backend/                    # Rust + Axum backend
│   ├── migrations/            # Database migrations
│   ├── src/
│   │   ├── api/              # REST endpoints
│   │   ├── calculations/     # Physics algorithms
│   │   ├── jobs/             # Background ETL tasks
│   │   ├── models/           # Database models
│   │   ├── services/         # Business logic
│   │   └── main.rs           # Entry point
│   └── Cargo.toml
├── frontend/                   # SvelteKit frontend
│   ├── src/
│   │   ├── routes/           # Pages and routing
│   │   └── lib/
│   │       ├── components/   # Reusable UI components
│   │       ├── stores/       # State management
│   │       └── api/          # API client
│   └── package.json
└── README.md
```

## 🧪 Testing

```bash
# Backend tests
cd backend
cargo test

# Frontend tests
cd frontend
npm test
```

## 📖 API Documentation

Once the backend is running, API documentation will be available at:
- http://localhost:3000/docs (future feature)

### Key Endpoints:
- `GET /api/v1/countries` - List all countries
- `GET /api/v1/spots/{id}` - Get spot details with conditions
- `GET /api/v1/spots/{id}/weather` - Get weather timeline
- `GET /api/v1/spots/map` - Get map markers

## 🔧 Development Workflow

1. **Database changes**: Create new migration with `sqlx migrate add <name>`
2. **Backend changes**: Code auto-reloads with `cargo watch -x run` (install via `cargo install cargo-watch`)
3. **Frontend changes**: Vite provides hot module reloading automatically

## 📦 Deployment

See [C:\Users\Jojo\.claude\plans\nested-frolicking-blanket.md](C:\Users\Jojo\.claude\plans\nested-frolicking-blanket.md) for detailed deployment instructions.

### Scheduled condition comparisons

ClimbCompare runs as a separate Python cron job; it does not change the Rust backend or its PostgreSQL database. Its SQLite database, generated report, backups, and logs are stored under the repository's `compare_data/` directory. The scheduled collector currently excludes 8a.nu.

On the server, as the `blocweather` user:

```bash
bash /opt/blocweather/deploy/setup-climbcompare.sh
cp /opt/blocweather/deploy/climbcompare.env.example ~/.config/climbcompare.env
chmod 600 ~/.config/climbcompare.env
```

The first setup requires `python3-venv` and `cron` (`sudo apt install python3-venv cron && sudo systemctl enable --now cron` on an existing server). Subsequent runs of `deploy.sh` install or update only BlocWeather's marked cron block, preserving unrelated crontab entries. If you already installed the old standalone ClimbCompare cron entries, remove them to avoid duplicate collection. Set `CONDICASTER_API_KEY` in the config file if CondiCaster collection is enabled. The latest-snapshot report and full-history report are written to `/opt/blocweather/compare_data/report.html` and `/opt/blocweather/compare_data/history-report.html`; the database is `/opt/blocweather/compare_data/climbcompare.sqlite`. Manual runs stream output and append logs under `/opt/blocweather/compare_data/logs/`; cron runs remain quiet unless they fail.

Both reports keep rock-dryness calls separate from overall condition ratings and show each service's rules for the shared climbable/not-climbable and Bad/Questionable/Decent/Good scales. The latest report compares the current calls; the history report shows every stored forecast vintage plus a de-duplicated view using the latest forecast issued before each valid hour ends. Its snapshot-date trends describe forecast outputs, not observed accuracy. SendTemps is shown as a temperature/humidity rating, not a rock-wetness forecast. Highset remains unavailable until its manually captured scores are approved and supplied.

### Protected insights

The `/insights` section provides read-only access to user condition reports (including CSV export), the latest-snapshot ClimbCompare analysis, and a separate full-history analysis. Report-viewer credentials are separate from admin credentials and cannot access the admin API. An admin can create and revoke individual report-viewer accounts under **Admin → Report access**; revoking an account immediately invalidates its active session. An authenticated admin can also open Insights using their existing admin session. Ensure the backend environment (`/opt/blocweather/.env` in deployment) has a unique `JWT_SECRET`; the backend no longer falls back to a public default.

The ClimbCompare visualization displays both generated report files. They become available after the scheduled report job has generated them. The backend reads `../compare_data/report.html` and the sibling `history-report.html` relative to its working directory by default; set `CLIMBCOMPARE_REPORT_PATH` or `CLIMBCOMPARE_HISTORY_REPORT_PATH` in the backend environment to override either path.

### Admin pipeline health

The Admin **Health** tab shows the last five ClimbCompare collection runs, the latest saved/skipped/error counts for each service, and recent weather-fetch and wetness-calculation results for every BlocWeather crag. Its summary counts healthy, warning, failing, and no-history pipeline components; search by crag name or filter to crags with warnings or failures. Green means no recent failures; yellow means at least one of the latest five runs failed; red means the latest three runs failed consecutively. Gray means there is no recorded history yet. BlocWeather run history is stored in PostgreSQL; ClimbCompare collection history and per-service results are stored in `compare_data/health/collect-runs.tsv` and `collect-services.tsv`. Per-service results begin appearing after the next collection run.

### Admin exports and location import

- **Reports → Export CSV** downloads the user reports, including comments and calculated saturation.
- **Spots → Export locations JSON** downloads countries, regions, and crags with their IDs and relationships.
- **Spots → Weather CSV** on each crag row downloads that crag's weather history and corresponding wetness calculations.
- **Admin → Download database backup** downloads a PostgreSQL custom-format dump generated with `pg_dump` on the backend host. Restore it to a database with `pg_restore --no-owner --no-acl --dbname=YOUR_DATABASE blocweather-database-YYYY-MM-DD.dump`.

To merge a locations JSON export into a local database, first apply all BlocWeather migrations to that database and enable PostGIS. Copy the downloaded JSON into the local repository, then from its root run:

```bash
DATABASE_URL='postgresql://blocweather:your_password@localhost:5432/blocweather' \
  python3 deploy/import-locations.py blocweather-location-data.json --dry-run

DATABASE_URL='postgresql://blocweather:your_password@localhost:5432/blocweather' \
  python3 deploy/import-locations.py blocweather-location-data.json
```

The importer preserves IDs and relationships, upserts matching IDs in one transaction, and leaves destination-only records untouched. It does not import weather history or user reports; use their CSV exports separately.

## 🤝 Contributing

This is a personal project, but feedback and suggestions are welcome!

## 📄 License

MIT License (or your preferred license)

## 🆘 Troubleshooting

### PostgreSQL Connection Issues
```bash
# Check if PostgreSQL is running
docker ps  # If using Docker
# or
pg_isready  # If installed locally

# Check .env file has correct DATABASE_URL
```

### Redis Connection Issues
```bash
# Check if Redis is running
docker ps  # If using Docker
# or
redis-cli ping  # Should return "PONG"
```

### Rust Compilation Issues
```bash
# Update Rust
rustup update

# Clean and rebuild
cargo clean
cargo build
```

## 📚 Resources

- [Rust Documentation](https://doc.rust-lang.org/)
- [Axum Guide](https://docs.rs/axum/latest/axum/)
- [SvelteKit Documentation](https://kit.svelte.dev/)
- [Open-Meteo API Docs](https://open-meteo.com/en/docs)
- [PostGIS Documentation](https://postgis.net/documentation/)
- [TimescaleDB Documentation](https://docs.timescale.com/)

http://localhost:5173/embed/spots/167850a8-bf32-4367-85b5-8f6f7f249467/chart

---

Built with ❤️ by climbers, for climbers
