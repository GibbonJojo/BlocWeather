"""beta.rocks: current conditions/dry windows and community reports (public API, no auth)."""

from __future__ import annotations

from datetime import datetime

from climbcompare.collectors import CollectResult
from climbcompare.db import Database
from climbcompare.http import HttpError
from climbcompare.registry import Crag

SOURCE = "beta_rocks"
BASE = "https://beta.rocks/api/v1"


def collect(
    db: Database,
    fetcher,
    crags: list[Crag],
    now: datetime,
    report_limit: int = 20,
) -> CollectResult:
    """Fetch conditions and recent condition reports once per beta.rocks id.

    Several crags can map to one beta.rocks crag (Fontainebleau); the payload is then stored
    for each of them, since it describes the same location.
    """
    result = CollectResult()
    fetched: dict[str, list[tuple[str, object]] | str] = {}
    for crag in crags:
        crag_id = crag.beta_rocks
        if not crag_id:
            result.skipped += 1
            continue
        if crag_id not in fetched:
            try:
                fetched[crag_id] = [
                    ("conditions", fetcher.get(f"{BASE}/crags/{crag_id}/conditions").data),
                    (
                        "reports",
                        fetcher.get(
                            f"{BASE}/crags/{crag_id}/reports",
                            {"category": "conditions", "limit": report_limit},
                        ).data,
                    ),
                ]
            except HttpError as exc:
                fetched[crag_id] = f"{exc}"
        entry = fetched[crag_id]
        if isinstance(entry, str):
            result.errors.append(f"{SOURCE}/{crag.slug}: {entry}")
            continue
        for kind, data in entry:
            db.add_snapshot(SOURCE, crag.slug, kind, data, now)
            result.saved += 1
    return result
