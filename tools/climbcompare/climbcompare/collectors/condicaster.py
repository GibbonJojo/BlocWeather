"""CondiCaster API (key issued personally by CondiCaster; free tier: 50 successful requests per UTC day).

One request returns one crag for one local date (a whole day of hours, or one daily record; both
count as one request), so a multi-day forecast costs one request per day and crag. Requests are
counted from the local snapshot table and collection stops before the daily allowance is exceeded.

Results may be used for private analysis; redistribution or publication of CondiCaster outputs
needs the provider's written permission.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from climbcompare.collectors import CollectResult
from climbcompare.db import Database
from climbcompare.http import HttpError
from climbcompare.registry import Crag

SOURCE = "condicaster"
BASE = "https://condicaster.wtf/api/v1"
DAILY_ALLOWANCE = 50
MIN_LEAD_DAYS, MAX_LEAD_DAYS = -4, 7


class AuthError(Exception):
    """Missing, inactive or invalid API key."""


def _headers(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}"}


def crag_id(crag: Crag) -> int | None:
    return crag.condicaster


def usage(fetcher, api_key: str):
    """Allowance info from the provider; does not consume the daily allowance."""
    return fetcher.get(f"{BASE}/developer/usage", headers=_headers(api_key)).data


def _call(fetcher, api_key: str, url: str, params: dict, result: CollectResult, label: str):
    """Return response data, or None after recording the problem. Raises AuthError on 401."""
    try:
        return fetcher.get(url, params, _headers(api_key)).data
    except HttpError as exc:
        if exc.status == 401:
            raise AuthError(str(exc)) from exc
        if exc.status == 429:
            retry = exc.headers.get("Retry-After", "?")
            result.notes.append(f"rate limit reached at {label} (Retry-After: {retry}s)")
            raise _Stop from exc
        result.errors.append(f"{SOURCE}/{label}: {exc}")
        return None


class _Stop(Exception):
    pass


def collect(
    db: Database,
    fetcher,
    crags: list[Crag],
    api_key: str,
    now: datetime,
    lead_days: tuple[int, ...] = (0, 1),
    resolution: str = "hourly",
    daily_limit: int = DAILY_ALLOWANCE,
    force: bool = False,
) -> CollectResult:
    """Request conditions for each lead day (crag-local date offset from today) and crag.

    Lead days are the outer loop, so when the budget runs out every crag already has the nearest
    day. A crag/date/resolution already stored today is skipped unless `force` is set.
    """
    if resolution not in ("daily", "hourly"):
        raise ValueError("resolution must be 'daily' or 'hourly'")
    for lead in lead_days:
        if not MIN_LEAD_DAYS <= lead <= MAX_LEAD_DAYS:
            raise ValueError(f"lead day {lead} outside {MIN_LEAD_DAYS}..{MAX_LEAD_DAYS}")
    result = CollectResult()
    kind = f"conditions_{resolution}"
    try:
        for lead in lead_days:
            for crag in crags:
                cid = crag_id(crag)
                if cid is None:
                    result.skipped += 1
                    continue
                local_today = now.astimezone(ZoneInfo(crag.tz)).date()
                target = (local_today + timedelta(days=lead)).isoformat()
                if not force and db.has_today(SOURCE, crag.slug, kind, target, now):
                    result.skipped += 1
                    continue
                if daily_limit - db.count_today(SOURCE, now) <= 0:
                    result.notes.append("daily budget used up; remaining requests skipped")
                    return result
                data = _call(
                    fetcher,
                    api_key,
                    f"{BASE}/crags/{cid}/conditions",
                    {"date": target, "resolution": resolution},
                    result,
                    f"{crag.slug}@{target}",
                )
                if data is None:
                    continue
                db.add_snapshot(SOURCE, crag.slug, kind, data, now, target=target)
                result.saved += 1
    except _Stop:
        pass
    return result
