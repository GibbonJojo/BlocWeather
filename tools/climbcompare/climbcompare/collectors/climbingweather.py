"""ClimbingWeather (US areas): 7-day hourly/daily forecast with a per-hour climbing score.

Uses the same public JSON endpoint the ClimbingWeather web app calls. Its robots.txt allows
crawling; requests are throttled and made once per area per snapshot.
"""

from __future__ import annotations

from datetime import datetime

from climbcompare.collectors import CollectResult
from climbcompare.db import Database
from climbcompare.http import HttpError
from climbcompare.registry import Crag

SOURCE = "climbingweather"
BASE = "https://api.climbingweather.com"


def collect(db: Database, fetcher, crags: list[Crag], now: datetime, days: int = 7) -> CollectResult:
    result = CollectResult()
    for crag in crags:
        if crag.climbingweather is None:
            result.skipped += 1
            continue
        try:
            data = fetcher.get(f"{BASE}/area/detail/{crag.climbingweather}", {"days": days}).data
        except HttpError as exc:
            result.errors.append(f"{SOURCE}/{crag.slug}: {exc}")
            continue
        db.add_snapshot(SOURCE, crag.slug, "forecast", data, now)
        result.saved += 1
    return result
