"""SQLite storage. Raw API payloads are kept (zlib-compressed) so they can be re-normalised later."""

from __future__ import annotations

import json
import sqlite3
import zlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_DB = Path(__file__).resolve().parents[3] / "compare_data" / "climbcompare.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id        INTEGER PRIMARY KEY,
    taken_at  TEXT NOT NULL,   -- UTC, YYYY-MM-DDTHH:MM:SSZ
    source    TEXT NOT NULL,
    crag      TEXT NOT NULL,
    kind      TEXT NOT NULL,
    target    TEXT,            -- e.g. forecast date requested
    payload   BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_snapshots_lookup ON snapshots (source, crag, kind, target, taken_at);

CREATE TABLE IF NOT EXISTS service_ids (
    crag        TEXT NOT NULL,
    service     TEXT NOT NULL,
    external_id TEXT NOT NULL,
    meta        TEXT,
    PRIMARY KEY (crag, service)
);

CREATE TABLE IF NOT EXISTS observations (
    id          INTEGER PRIMARY KEY,
    crag        TEXT NOT NULL,
    observed_at TEXT NOT NULL,  -- UTC
    state       TEXT NOT NULL CHECK (state IN ('dry', 'damp', 'wet')),
    observer    TEXT,
    note        TEXT
);

-- Logged ascents, deliberately without any user information.
CREATE TABLE IF NOT EXISTS ascents (
    source      TEXT NOT NULL,
    ascent_id   INTEGER NOT NULL,
    crag        TEXT NOT NULL,
    day         TEXT NOT NULL,  -- date the climber logged, YYYY-MM-DD
    grade_index INTEGER,
    difficulty  TEXT,
    style       TEXT,
    tries       INTEGER,
    sector      TEXT,
    route       TEXT,
    fetched_at  TEXT NOT NULL,
    PRIMARY KEY (source, ascent_id)
);
CREATE INDEX IF NOT EXISTS idx_ascents_crag_day ON ascents (crag, day);
"""


def utc_stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Database:
    def __init__(self, path: Path | str = DEFAULT_DB):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def backup(self, target: Path | str) -> None:
        """Write a consistent copy (safe while another process is writing)."""
        dest = sqlite3.connect(target)
        try:
            self.conn.backup(dest)
        finally:
            dest.close()

    # -- snapshots -----------------------------------------------------

    def add_snapshot(
        self,
        source: str,
        crag: str,
        kind: str,
        payload: Any,
        taken_at: datetime,
        target: str | None = None,
    ) -> int:
        blob = zlib.compress(json.dumps(payload, separators=(",", ":")).encode())
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO snapshots (taken_at, source, crag, kind, target, payload)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (utc_stamp(taken_at), source, crag, kind, target, blob),
            )
        return cur.lastrowid

    def load_payload(self, snapshot_id: int) -> Any:
        row = self.conn.execute("SELECT payload FROM snapshots WHERE id = ?", (snapshot_id,)).fetchone()
        return json.loads(zlib.decompress(row["payload"]))

    def latest_snapshot(self, source: str, crag: str, kind: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT id, taken_at FROM snapshots WHERE source = ? AND crag = ? AND kind = ?"
            " ORDER BY taken_at DESC, id DESC LIMIT 1",
            (source, crag, kind),
        ).fetchone()

    def latest_snapshots_by_target(self, source: str, crag: str, kind: str) -> list[sqlite3.Row]:
        """Newest snapshot for each distinct target date (one row for kinds without a target)."""
        return self.conn.execute(
            "SELECT s.id, s.target FROM snapshots s WHERE s.source = ? AND s.crag = ? AND s.kind = ?"
            " AND s.id = (SELECT id FROM snapshots WHERE source = s.source AND crag = s.crag"
            " AND kind = s.kind AND target IS s.target ORDER BY taken_at DESC, id DESC LIMIT 1)"
            " ORDER BY s.target",
            (source, crag, kind),
        ).fetchall()

    def snapshots_for(self, source: str, crag: str, kind: str) -> list[sqlite3.Row]:
        """All stored snapshots of a kind, oldest first."""
        return self.conn.execute(
            "SELECT id, taken_at, target FROM snapshots"
            " WHERE source = ? AND crag = ? AND kind = ? ORDER BY taken_at, id",
            (source, crag, kind),
        ).fetchall()

    def count_today(self, source: str, now: datetime) -> int:
        """Number of snapshots stored for `source` on the current UTC day."""
        day = utc_stamp(now)[:10]
        return self.conn.execute(
            "SELECT COUNT(*) FROM snapshots WHERE source = ? AND substr(taken_at, 1, 10) = ?",
            (source, day),
        ).fetchone()[0]

    def has_today(self, source: str, crag: str, kind: str, target: str | None, now: datetime) -> bool:
        day = utc_stamp(now)[:10]
        row = self.conn.execute(
            "SELECT 1 FROM snapshots WHERE source = ? AND crag = ? AND kind = ? AND target IS ?"
            " AND substr(taken_at, 1, 10) = ? LIMIT 1",
            (source, crag, kind, target, day),
        ).fetchone()
        return row is not None

    def snapshot_counts(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT source, kind, COUNT(*) AS n, MIN(taken_at) AS first, MAX(taken_at) AS last"
            " FROM snapshots GROUP BY source, kind ORDER BY source, kind"
        ).fetchall()

    # -- external ids --------------------------------------------------

    def get_service_id(self, crag: str, service: str) -> str | None:
        row = self.conn.execute(
            "SELECT external_id FROM service_ids WHERE crag = ? AND service = ?", (crag, service)
        ).fetchone()
        return row["external_id"] if row else None

    def set_service_id(self, crag: str, service: str, external_id: str, meta: dict | None = None) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO service_ids (crag, service, external_id, meta) VALUES (?, ?, ?, ?)"
                " ON CONFLICT (crag, service) DO UPDATE SET external_id = excluded.external_id,"
                " meta = excluded.meta",
                (crag, service, str(external_id), json.dumps(meta) if meta else None),
            )

    # -- ascents -------------------------------------------------------

    def add_ascents(self, source: str, crag: str, rows: list[dict], fetched_at: datetime) -> int:
        """Insert ascents, ignoring ones already stored. Returns the number of new rows."""
        before = self.conn.total_changes
        with self.conn:
            self.conn.executemany(
                "INSERT OR IGNORE INTO ascents"
                " (source, ascent_id, crag, day, grade_index, difficulty, style, tries, sector, route, fetched_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        source,
                        row["ascent_id"],
                        crag,
                        row["day"],
                        row.get("grade_index"),
                        row.get("difficulty"),
                        row.get("style"),
                        row.get("tries"),
                        row.get("sector"),
                        row.get("route"),
                        utc_stamp(fetched_at),
                    )
                    for row in rows
                ],
            )
        return self.conn.total_changes - before

    def ascent_summary(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT source, crag, COUNT(*) AS n, MIN(day) AS first, MAX(day) AS last"
            " FROM ascents GROUP BY source, crag ORDER BY source, crag"
        ).fetchall()

    # -- ground truth --------------------------------------------------

    def add_observation(
        self, crag: str, observed_at: datetime, state: str, observer: str | None = None, note: str | None = None
    ) -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO observations (crag, observed_at, state, observer, note) VALUES (?, ?, ?, ?, ?)",
                (crag, utc_stamp(observed_at), state, observer, note),
            )
        return cur.lastrowid

    def observations(self) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT crag, observed_at, state FROM observations ORDER BY observed_at").fetchall()
