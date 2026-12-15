"""BlocWeather (own service): hourly rock saturation estimate plus the weather it is based on."""

from __future__ import annotations

from datetime import datetime, timedelta

from climbcompare.collectors import CollectResult
from climbcompare.db import Database
from climbcompare.http import HttpError
from climbcompare.registry import Crag

SOURCE = "blocweather"
BASE = "https://blocweather.com/api/v1"
KINDS = ("conditions", "weather")


def _iso_ms(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _spot_id(db: Database, fetcher, crag: Crag) -> str:
    cached = db.get_service_id(crag.slug, SOURCE)
    if cached:
        return cached
    spot = fetcher.get(f"{BASE}/data/{crag.blocweather}").data
    db.set_service_id(crag.slug, SOURCE, spot["id"], {"path": crag.blocweather})
    return spot["id"]


def collect(
    db: Database,
    fetcher,
    crags: list[Crag],
    now: datetime,
    past_hours: int = 48,
    horizon_days: int = 14,
) -> CollectResult:
    """Store `conditions` and `weather` for [now - past_hours, now + horizon_days] per crag.

    The window starts in the past so the stored data also contains the model's view of recent
    hours (weather rows carry `is_forecast`).
    """
    result = CollectResult()
    hour = now.replace(minute=0, second=0, microsecond=0)
    params = {"start": _iso_ms(hour - timedelta(hours=past_hours)), "end": _iso_ms(hour + timedelta(days=horizon_days))}
    for crag in crags:
        if not crag.blocweather:
            result.skipped += 1
            continue
        try:
            spot_id = _spot_id(db, fetcher, crag)
            for kind in KINDS:
                data = fetcher.get(f"{BASE}/spots/{spot_id}/{kind}", params).data
                db.add_snapshot(SOURCE, crag.slug, kind, data, now)
                result.saved += 1
        except HttpError as exc:
            result.errors.append(f"{SOURCE}/{crag.slug}: {exc}")
    return result
