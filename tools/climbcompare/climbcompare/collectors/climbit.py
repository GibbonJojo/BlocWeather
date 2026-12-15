"""Climbit (US crags only): hourly forecast with the Climbit score, stars and headline.

Climbit's public area pages load their data from https://climbitscore.com/graphql without any
login; this module sends the same kind of anonymous query, throttled and only for the handful of
areas in the registry. Its terms (section 7) prohibit scraping "in violation of applicable law or
these Terms" and abusive automation, and claim ownership of its data compilations, so: keep the
volume low, do not republish the data, and do not use any account-only features.

The score is computed server-side from the forecast plus optional user preferences. We send no
preferences, so the stored scores are Climbit's defaults. Temperatures come back in Fahrenheit.
"""

from __future__ import annotations

from datetime import datetime

from climbcompare.collectors import CollectResult
from climbcompare.db import Database
from climbcompare.http import HttpError
from climbcompare.registry import Crag

SOURCE = "climbit"
URL = "https://climbitscore.com/graphql"

LOOKUP_QUERY = """query($lat: String!, $lon: String!) {
  areaByLatLong(latitude: $lat, longitude: $lon) { id name path latitude longitude }
}"""

FORECAST_QUERY = """query($id: String!) {
  area(id: $id) {
    id name path timezone latitude longitude
    forecasts(daytimeOnly: false) {
      hourlyForecast {
        time temperature apparentTemperature relativeHumidity dewpoint windSpeed cloudCover
        precipitationProbability quantitativePrecipitation precipitationSource
        sunshineDurationMinutes
        climbit { climbitScore climbitScorePercentage climbitStars explanation { headline } }
      }
      dailyForecast { date minTemperature maxTemperature precipitationHours quantitativePrecipitation }
    }
  }
}"""


class GraphQLError(Exception):
    pass


def _query(fetcher, query: str, variables: dict) -> dict:
    payload = fetcher.post_json(URL, {"query": query, "variables": variables}).data
    if payload.get("errors") or not payload.get("data"):
        raise GraphQLError(str(payload.get("errors"))[:300])
    return payload


def area_id(db: Database, crag: Crag) -> str | None:
    return db.get_service_id(crag.slug, SOURCE)


def resolve(db: Database, fetcher, crags: list[Crag], now: datetime) -> CollectResult:
    """Map each US crag to the nearest Climbit area (a leaf area, often a single boulder).

    The matched path is printed so the choice can be reviewed.
    """
    result = CollectResult()
    for crag in crags:
        if crag.group != "us" or area_id(db, crag):
            result.skipped += 1
            continue
        if crag.climbit:
            db.set_service_id(crag.slug, SOURCE, crag.climbit, {"source": "crags.toml"})
            result.notes.append(f"{crag.slug} -> {crag.climbit} (from registry)")
            continue
        try:
            payload = _query(fetcher, LOOKUP_QUERY, {"lat": str(crag.lat), "lon": str(crag.lon)})
        except (HttpError, GraphQLError) as exc:
            result.errors.append(f"{SOURCE}/{crag.slug}: {exc}")
            continue
        area = payload["data"].get("areaByLatLong")
        if not area:
            result.errors.append(f"{SOURCE}/{crag.slug}: no area near {crag.lat}, {crag.lon}")
            continue
        db.add_snapshot(SOURCE, crag.slug, "area_lookup", payload, now)
        db.set_service_id(crag.slug, SOURCE, area["id"], {"name": area.get("name"), "path": area.get("path")})
        result.saved += 1
        result.notes.append(f"{crag.slug} -> {area['id']} {area.get('path')}")
    return result


def collect(db: Database, fetcher, crags: list[Crag], now: datetime) -> CollectResult:
    result = CollectResult()
    for crag in crags:
        if crag.group != "us":
            result.skipped += 1
            continue
        cid = area_id(db, crag)
        if not cid:
            result.skipped += 1
            result.notes.append(f"{crag.slug}: no Climbit area id yet, run climbit-resolve")
            continue
        try:
            payload = _query(fetcher, FORECAST_QUERY, {"id": cid})
        except (HttpError, GraphQLError) as exc:
            result.errors.append(f"{SOURCE}/{crag.slug}: {exc}")
            continue
        db.add_snapshot(SOURCE, crag.slug, "forecast", payload, now)
        result.saved += 1
    return result
