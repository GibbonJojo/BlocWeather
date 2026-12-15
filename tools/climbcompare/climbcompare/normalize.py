"""Turn each service's raw payload into hourly rock-wetness readings on a common scale.

Common scale (one `Reading` per crag and UTC hour):
  dry   rock is expected to be climbable as far as moisture is concerned
  damp  possibly damp (condensation, sweating rock, humidity, partial saturation)
  wet   rain falling, or rock expected to be wet

The services do not predict the same thing. BlocWeather models rock saturation, beta.rocks
publishes wet-rock flags, ClimbingWeather and Climbit publish an overall climbing score that mixes
temperature, wind and moisture. For the latter two only the moisture part is used: the
ClimbingWeather `factors` list and the Climbit headline plus hourly rain. The thresholds and
keyword lists below are our own interpretation and are the main assumption of the comparison.

Readings marked `binary_only` come from sources that only say "dry or not" for that hour (beta.rocks
beyond 24 h, CondiCaster); they are used for dry/not-dry comparisons but not for three-state ones.
CondiCaster publishes no rock-wetness state at all: its hourly data has the CondiScore and rain. We
treat a CondiScore of 3 or more as (at least partly) dry and anything lower as not dry (wet while
rain falls, otherwise damp). The score also reflects temperature and wind, so low scores in the cold
are read as not dry. Without a score we fall back to rain alone.
8a.nu publishes an hourly rock state (`rock`, for the side it recommends) and a 0-100 score; the state
is used as given and the score is divided by 20 to match the 0-5 scale of the others.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from climbcompare.db import Database
from climbcompare.registry import Crag

STATES = ("dry", "damp", "wet")
SOURCES = ("blocweather", "beta_rocks", "climbingweather", "climbit", "condicaster", "eight_a")
KINDS = {
    "blocweather": "conditions",
    "beta_rocks": "conditions",
    "climbingweather": "forecast",
    "climbit": "forecast",
    "condicaster": "conditions_hourly",
    "eight_a": "conditions",
}

DAY_START, DAY_END = 8, 18  # local hours that count as "climbing hours"

BLOCWEATHER_DRY_BELOW = 0.25  # mean of min/max rock saturation
BLOCWEATHER_WET_FROM = 0.65
CLIMBINGWEATHER_WET = {"rain", "snow", "wet"}
CLIMBINGWEATHER_DAMP = {"damp", "sweatingRock"}
CLIMBIT_WET_HEADLINE = re.compile(r"\b(wet|rain\w*|snow\w*|drizzle)\b", re.IGNORECASE)
CLIMBIT_DAMP_HEADLINE = re.compile(r"\btoo humid\b", re.IGNORECASE)
CLIMBIT_RAIN_MM = 0.1
CONDICASTER_RAIN_MM = 0.1
CONDICASTER_DRY_SCORE = 3  # CondiScore at or above this counts as (at least partly) dry
MM_PER_INCH = 25.4


@dataclass(frozen=True)
class Reading:
    source: str
    crag: str
    hour: datetime  # UTC, top of the hour
    state: str
    binary_only: bool = False
    score: float | None = None  # the service's own overall climbing score, 0-5 scale

    @property
    def dry(self) -> bool:
        return self.state == "dry"


def local_to_utc(text: str, tz: str) -> datetime:
    """Parse a naive local timestamp such as '2026-12-14T05:00' (extra suffixes are ignored)."""
    return datetime.fromisoformat(text[:16]).replace(tzinfo=ZoneInfo(tz)).astimezone(UTC)


def is_daytime(crag: Crag, hour: datetime) -> bool:
    return DAY_START <= hour.astimezone(ZoneInfo(crag.tz)).hour < DAY_END


def blocweather_readings(crag: Crag, payload: list[dict]) -> list[Reading]:
    out = []
    for row in payload:
        low, high = row.get("min_saturation"), row.get("max_saturation")
        if low is None or high is None:
            continue
        mean = (low + high) / 2
        state = "dry" if mean < BLOCWEATHER_DRY_BELOW else "damp" if mean < BLOCWEATHER_WET_FROM else "wet"
        out.append(Reading("blocweather", crag.slug, datetime.fromisoformat(row["timestamp"]).astimezone(UTC), state))
    return out


def beta_rocks_readings(crag: Crag, payload: dict) -> list[Reading]:
    """Hourly flags for the first 24 h, then the multi-day `dry_windows` (dry or not dry)."""
    conditions = payload["data"]["conditions"]
    out = []
    last_local = None
    for row in conditions.get("hourly_conditions") or []:
        flags = row.get("flags") or {}
        if flags.get("rain_now") or flags.get("wet_rock_likely"):
            state = "wet"
        elif flags.get("condensation_risk") or flags.get("high_humidity"):
            state = "damp"
        else:
            state = "dry"
        out.append(Reading("beta_rocks", crag.slug, local_to_utc(row["time"], crag.tz), state))
        last_local = datetime.fromisoformat(row["time"][:16])

    # Window bounds are crag-local wall-clock times (the "Z" suffix on `end` is misleading).
    windows = [
        (datetime.fromisoformat(w["start"][:16]), datetime.fromisoformat(w["end"][:16]))
        for w in conditions.get("dry_windows") or []
    ]
    if not windows:
        return out
    dry_hours = set()
    for start, end in windows:
        t = start
        while t < end:
            dry_hours.add(t)
            t += timedelta(hours=1)
    t = last_local + timedelta(hours=1) if last_local else min(start for start, _ in windows)
    stop = max(end for _, end in windows)
    while t < stop:
        if t in dry_hours:
            state = "dry"
        elif DAY_START <= t.hour < DAY_END:
            state = "damp"
        else:
            t += timedelta(hours=1)
            continue
        hour = t.replace(tzinfo=ZoneInfo(crag.tz)).astimezone(UTC)
        out.append(Reading("beta_rocks", crag.slug, hour, state, binary_only=True))
        t += timedelta(hours=1)
    return out


def climbingweather_readings(crag: Crag, payload: dict) -> list[Reading]:
    out = []
    for row in payload["forecast"]["hourly"]["data"]:
        factors = set((row.get("climb") or {}).get("factors") or [])
        if factors & CLIMBINGWEATHER_WET:
            state = "wet"
        elif factors & CLIMBINGWEATHER_DAMP:
            state = "damp"
        else:
            state = "dry"
        out.append(
            Reading(
                "climbingweather",
                crag.slug,
                datetime.fromtimestamp(row["time"], UTC),
                state,
                score=(row.get("climb") or {}).get("score"),
            )
        )
    return out


def climbit_readings(crag: Crag, payload: dict) -> list[Reading]:
    out = []
    for row in payload["data"]["area"]["forecasts"]["hourlyForecast"]:
        headline = ((row.get("climbit") or {}).get("explanation") or {}).get("headline") or ""
        rain_mm = (row.get("quantitativePrecipitation") or 0) * MM_PER_INCH  # Climbit returns inches
        if CLIMBIT_WET_HEADLINE.search(headline) or rain_mm >= CLIMBIT_RAIN_MM:
            state = "wet"
        elif CLIMBIT_DAMP_HEADLINE.search(headline):
            state = "damp"
        else:
            state = "dry"
        out.append(
            Reading(
                "climbit",
                crag.slug,
                local_to_utc(row["time"], crag.tz),
                state,
                score=(row.get("climbit") or {}).get("climbitStars"),
            )
        )
    return out


def condicaster_readings(crag: Crag, payload: dict) -> list[Reading]:
    """Hourly records only (daily payloads carry no per-hour data); dry from CondiScore >= 3."""
    out = []
    for row in payload.get("data") or []:
        rain = row.get("rain_mm")
        score = row.get("condiscore")
        if "valid_at" not in row or (rain is None and score is None):
            continue
        raining = rain is not None and rain >= CONDICASTER_RAIN_MM
        if score is not None:
            state = "dry" if score >= CONDICASTER_DRY_SCORE else ("wet" if raining else "damp")
        else:
            state = "wet" if raining else "dry"
        hour = datetime.fromisoformat(row["valid_at"]).astimezone(UTC)
        out.append(Reading("condicaster", crag.slug, hour, state, binary_only=True, score=score))
    return out


EIGHT_A_STATES = {"dry": "dry", "damp": "damp", "wet": "wet"}
EIGHT_A_SCORE_SCALE = 20  # 0-100 -> 0-5


def eight_a_readings(crag: Crag, payload: dict) -> list[Reading]:
    """Hourly series (crag-local timestamps). Only "dry" has been seen so far; other values are skipped."""
    out = []
    for row in (payload.get("hourly") or {}).get("series") or []:
        state = EIGHT_A_STATES.get(row.get("rock"))
        if state is None or not row.get("at"):
            continue
        score = row.get("score")
        out.append(
            Reading(
                "eight_a",
                crag.slug,
                local_to_utc(row["at"], crag.tz),
                state,
                score=score / EIGHT_A_SCORE_SCALE if score is not None else None,
            )
        )
    return out


ADAPTERS = {
    "blocweather": blocweather_readings,
    "beta_rocks": beta_rocks_readings,
    "climbingweather": climbingweather_readings,
    "climbit": climbit_readings,
    "condicaster": condicaster_readings,
    "eight_a": eight_a_readings,
}


def load_readings(db: Database, crags: list[Crag]) -> list[Reading]:
    """Readings from the latest stored snapshot of every source, crag and target date."""
    out = []
    for crag in crags:
        for source in SOURCES:
            for snapshot in db.latest_snapshots_by_target(source, crag.slug, KINDS[source]):
                out.extend(ADAPTERS[source](crag, db.load_payload(snapshot["id"])))
    return out


def load_saturation(db: Database, crags: list[Crag]) -> dict[str, dict[datetime, tuple[float, float]]]:
    """BlocWeather rock saturation (min, max) per crag and UTC hour, for plotting."""
    out: dict[str, dict[datetime, tuple[float, float]]] = {}
    for crag in crags:
        snapshot = db.latest_snapshot("blocweather", crag.slug, "conditions")
        if snapshot is None:
            continue
        out[crag.slug] = {
            datetime.fromisoformat(row["timestamp"]).astimezone(UTC): (row["min_saturation"], row["max_saturation"])
            for row in db.load_payload(snapshot["id"])
            if row.get("min_saturation") is not None and row.get("max_saturation") is not None
        }
    return out


def load_precipitation(db: Database, crags: list[Crag]) -> dict[str, dict[datetime, float]]:
    """Hourly precipitation in mm per crag, from the BlocWeather weather snapshot (shared reference)."""
    out: dict[str, dict[datetime, float]] = {}
    for crag in crags:
        snapshot = db.latest_snapshot("blocweather", crag.slug, "weather")
        if snapshot is None:
            continue
        hours = {}
        for row in db.load_payload(snapshot["id"]):
            if row.get("precipitation_mm") is not None:
                hours[datetime.fromisoformat(row["timestamp"]).astimezone(UTC)] = float(row["precipitation_mm"])
        out[crag.slug] = hours
    return out
