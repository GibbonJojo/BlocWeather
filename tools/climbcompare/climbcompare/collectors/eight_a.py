"""8a.nu (Vertical-Life): rock conditions and logged ascents per crag.

- `collect_conditions` stores the raw `.../crags/<path>/conditions` payload as a snapshot (hourly rock
  state, rain, scores, crowd reports). It joins the comparison as the source `eight_a`.
- `collect` fetches logged ascents (a proxy for climbable rock) into the `ascents` table.

Not used until Vertical-Life has agreed to this use: their terms forbid scripted access, so these
must only be run with their permission and the credentials they provide. Nothing here logs in or
works around a login or bot protection; credentials come from the environment and are sent as given:

    EIGHT_A_AUTHORIZATION   value of the Authorization header, e.g. "Bearer <token>"
    EIGHT_A_COOKIE          value of the Cookie header (only if Vertical-Life says to use a session)

Of the ascents only what the comparison needs is stored: crag, logged day, grade, style, tries,
sector and route. User names, avatars and comments are dropped. Projects (attempts) and duplicates
are skipped.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Mapping

from climbcompare.collectors import CollectResult
from climbcompare.db import Database
from climbcompare.http import HttpError
from climbcompare.registry import Crag

SOURCE = "eight_a"
ROOT = "https://www.8a.nu/api/unification/outdoor/v1/web"
BASE = f"{ROOT}/crags"
AUTHORIZATION_ENV = "EIGHT_A_AUTHORIZATION"
COOKIE_ENV = "EIGHT_A_COOKIE"


class AuthError(Exception):
    """The API refused the request (401/403): missing, wrong or expired credentials."""


def auth_headers(env: Mapping[str, str]) -> dict[str, str]:
    headers = {}
    if env.get(AUTHORIZATION_ENV):
        headers["Authorization"] = env[AUTHORIZATION_ENV]
    if env.get(COOKIE_ENV):
        headers["Cookie"] = env[COOKIE_ENV]
    return headers


def parse_ascent(item: dict) -> dict | None:
    """Reduce one API item to the stored fields; None for projects, duplicates and malformed items."""
    if item.get("project") or item.get("duplicate"):
        return None
    ascent_id, date = item.get("ascentId"), item.get("date")
    if ascent_id is None or not date:
        return None
    return {
        "ascent_id": int(ascent_id),
        "day": str(date)[:10],  # logged with a dummy time of 12:00 UTC, only the date is meaningful
        "grade_index": item.get("gradeIndex"),
        "difficulty": item.get("difficulty"),
        "style": item.get("type"),
        "tries": item.get("tries"),
        "sector": item.get("sectorSlug"),
        "route": item.get("zlaggableSlug"),
    }


def ascents_url(crag: Crag) -> str | None:
    """Ascents of a crag, or of a whole area (`eight_a_ascents = \"areas/<country>/<area>\"`)."""
    if crag.eight_a_ascents:
        return f"{ROOT}/{crag.eight_a_ascents}/ascents"
    if crag.eight_a:
        return f"{BASE}/{crag.eight_a}/ascents"
    return None


def collect_conditions(
    db: Database, fetcher, crags: list[Crag], now: datetime, headers: dict[str, str] | None = None
) -> CollectResult:
    """One request per distinct 8a crag; crags sharing it (Fontainebleau) each get the snapshot."""
    result = CollectResult()
    fetched: dict[str, dict] = {}
    for crag in crags:
        if not crag.eight_a:
            result.skipped += 1
            continue
        url = f"{BASE}/{crag.eight_a}/conditions"
        if url not in fetched:
            try:
                fetched[url] = fetcher.get(url, None, headers).data
            except HttpError as exc:
                if exc.status in (401, 403):
                    raise AuthError(f"HTTP {exc.status} from {url}") from exc
                result.errors.append(f"{SOURCE}/{crag.slug}: {exc}")
                continue
        data = fetched[url]
        db.add_snapshot(SOURCE, crag.slug, "conditions", data, now)
        result.saved += 1
        if data.get("state") == "locked":
            result.notes.append(f"{crag.slug}: payload state is 'locked', check what the account or key may see")
    return result


def collect(
    db: Database,
    fetcher,
    crags: list[Crag],
    now: datetime,
    since_days: int = 14,
    max_pages: int = 50,
    headers: dict[str, str] | None = None,
) -> CollectResult:
    """Fetch the newest ascents per crag back to `now - since_days` (newest first, 20 per page).

    Ascents are logged after the fact, so recent days are fetched again on every run; rows already
    stored are ignored.
    """
    result = CollectResult()
    cutoff = (now - timedelta(days=since_days)).date().isoformat()
    seen: set[str] = set()
    for crag in crags:
        url = ascents_url(crag)
        if not url:
            result.skipped += 1
            continue
        if url in seen:
            result.notes.append(f"{crag.slug}: shares its 8a ascents with an earlier crag, not fetched again")
            continue
        seen.add(url)
        new = 0
        for page_index in range(max_pages):
            try:
                data = fetcher.get(url, {"pageIndex": page_index}, headers).data
            except HttpError as exc:
                if exc.status in (401, 403):
                    raise AuthError(f"HTTP {exc.status} from {url}") from exc
                result.errors.append(f"{SOURCE}/{crag.slug}: {exc}")
                break
            items = data.get("items") or []
            rows = [row for item in items if (row := parse_ascent(item))]
            recent = [row for row in rows if row["day"] >= cutoff]
            new += db.add_ascents(SOURCE, crag.slug, recent, now)
            if not (data.get("pagination") or {}).get("hasNext") or not items:
                break
            if all(str(item.get("date", ""))[:10] < cutoff for item in items):
                break  # the list is newest first, nothing further back is needed
        else:
            result.notes.append(f"{crag.slug}: stopped after {max_pages} pages, older ascents in the window may be missing")
        result.saved += new
    return result
