"""Compare normalised rock-wetness readings across services and crags.

Everything here works on the latest snapshot per source and crag, restricted by default to local
climbing hours (08-18). Sections of the report:

1. Wetness state distribution per source.
2. Pairwise agreement between sources on the crags and hours they both cover.
3. Dry share per crag and source for the next days, with the spread between sources.
4. Crags where the sources disagree most.
5. Rain-recovery check: how often a source calls an hour dry shortly after rain that the shared
   reference (BlocWeather hourly precipitation) reports. Not independent ground truth, but a
   physical sanity check that works without observations.
6. Accuracy against on-site observations (`climbcompare observe`), if any exist.
7. Mean overall score of the scoring services (ClimbingWeather, Climbit, CondiCaster) by the
   BlocWeather rock state of the same hour: does their score react to modelled wetness?
8. Service-specific climbability calls and Bad/Questionable/Decent/Good categories, pairwise agreement,
   relative optimism and time to the first climbable call after rain.
9. Service niches and reported input parameters.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from functools import cache
from itertools import combinations
from zoneinfo import ZoneInfo

from climbcompare.normalize import (
    OTHER_RECOVERY_HOURS,
    POROUS_RECOVERY_HOURS,
    POROUS_ROCK,
    SOURCES,
    Reading,
    is_daytime,
    recovery_hours,
)
from climbcompare.registry import Crag

RAIN_MM = 1.0  # precipitation threshold for rain-recovery checks and rain episodes

Index = dict[tuple[str, datetime], dict[str, Reading]]


def build_index(readings: list[Reading]) -> Index:
    index: Index = defaultdict(dict)
    for reading in readings:
        index[(reading.crag, reading.hour)][reading.source] = reading
    return index


@cache
def _zone(name: str) -> ZoneInfo:
    return ZoneInfo(name)


def local_date(crag: Crag, hour: datetime) -> date:
    return hour.astimezone(_zone(crag.tz)).date()


def _eligible(index: Index, crags: dict[str, Crag], daytime_only: bool):
    for (slug, hour), by_source in index.items():
        crag = crags.get(slug)
        if crag is not None and (not daytime_only or is_daytime(crag, hour)):
            yield crag, hour, by_source


# -- 1. distribution -----------------------------------------------------


def state_distribution(index: Index, crags: dict[str, Crag], daytime_only: bool = True) -> dict[str, Counter]:
    out: dict[str, Counter] = defaultdict(Counter)
    for _, _, by_source in _eligible(index, crags, daytime_only):
        for source, reading in by_source.items():
            out[source][reading.state] += 1
    return out


# -- 2. pairwise agreement -----------------------------------------------


@dataclass
class PairStats:
    a: str
    b: str
    hours: int
    crags: int
    agree: float  # share of hours with the same dry / not-dry call
    kappa: float | None  # chance-corrected version of `agree`
    hours3: int  # hours where both sources give a real three-state value
    exact3: float | None
    hard: float | None  # share of those hours where one says dry and the other wet


def pairwise(index: Index, crags: dict[str, Crag], daytime_only: bool = True) -> list[PairStats]:
    stats = []
    for a, b in combinations(SOURCES, 2):
        n = same = a_dry = b_dry = 0
        n3 = exact = hard = 0
        seen = set()
        for crag, _, by_source in _eligible(index, crags, daytime_only):
            ra, rb = by_source.get(a), by_source.get(b)
            if ra is None or rb is None:
                continue
            n += 1
            seen.add(crag.slug)
            same += ra.dry == rb.dry
            a_dry += ra.dry
            b_dry += rb.dry
            if not (ra.binary_only or rb.binary_only):
                n3 += 1
                exact += ra.state == rb.state
                hard += {ra.state, rb.state} == {"dry", "wet"}
        if n == 0:
            continue
        p_o = same / n
        p_e = (a_dry / n) * (b_dry / n) + (1 - a_dry / n) * (1 - b_dry / n)
        kappa = (p_o - p_e) / (1 - p_e) if p_e < 1 else None
        stats.append(
            PairStats(a, b, n, len(seen), p_o, kappa, n3, exact / n3 if n3 else None, hard / n3 if n3 else None)
        )
    return stats


# -- 3. dry share per crag ---------------------------------------------


def dry_hours(
    index: Index, crags: dict[str, Crag], start: date, days: int, daytime_only: bool = True
) -> dict[tuple[str, date], dict[str, list[int]]]:
    """{(crag, local date): {source: [dry hours, hours]}} for the days start .. start+days-1."""
    end = start + timedelta(days=days)
    out: dict[tuple[str, date], dict[str, list[int]]] = defaultdict(dict)
    for crag, hour, by_source in _eligible(index, crags, daytime_only):
        day = local_date(crag, hour)
        if not start <= day < end:
            continue
        for source, reading in by_source.items():
            cell = out[(crag.slug, day)].setdefault(source, [0, 0])
            cell[0] += reading.dry
            cell[1] += 1
    return out


def crag_dry_share(table: dict[tuple[str, date], dict[str, list[int]]]) -> dict[str, dict[str, float]]:
    totals: dict[str, dict[str, list[int]]] = defaultdict(dict)
    for (slug, _), cells in table.items():
        for source, (dry, n) in cells.items():
            acc = totals[slug].setdefault(source, [0, 0])
            acc[0] += dry
            acc[1] += n
    return {slug: {s: dry / n for s, (dry, n) in cells.items() if n} for slug, cells in totals.items()}


# -- 4. contested crags --------------------------------------------------


def contested(index: Index, crags: dict[str, Crag], daytime_only: bool = True) -> list[tuple[str, int, float]]:
    """(crag, hours, mean share of source pairs that disagree on dry / not dry), highest first."""
    totals: dict[str, list[float]] = defaultdict(lambda: [0, 0.0])
    for crag, _, by_source in _eligible(index, crags, daytime_only):
        dry = [r.dry for r in by_source.values()]
        if len(dry) < 2:
            continue
        pairs = len(dry) * (len(dry) - 1) / 2
        differing = sum(x != y for x, y in combinations(dry, 2))
        totals[crag.slug][0] += 1
        totals[crag.slug][1] += differing / pairs
    rows = [(slug, int(n), total / n) for slug, (n, total) in totals.items()]
    return sorted(rows, key=lambda row: -row[2])


# -- 5. rain recovery ---------------------------------------------------


def rain_recovery(
    index: Index,
    crags: dict[str, Crag],
    precipitation: dict[str, dict[datetime, float]],
    daytime_only: bool = True,
) -> dict[str, tuple[int, int]]:
    """{source: (hours after rain, of which called dry)}.

    An hour counts when the reference reports at least RAIN_MM of precipitation in the preceding
    recovery window (24 h for porous rock, 6 h otherwise) and has data for the whole window.
    """
    out: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for crag, hour, by_source in _eligible(index, crags, daytime_only):
        reference = precipitation.get(crag.slug)
        if not reference:
            continue
        window = [reference.get(hour - timedelta(hours=k)) for k in range(recovery_hours(crag))]
        if None in window or sum(window) < RAIN_MM:
            continue
        for source, reading in by_source.items():
            out[source][0] += 1
            out[source][1] += reading.dry
    return {source: (n, dry) for source, (n, dry) in out.items()}


# -- 6. observations ----------------------------------------------------


def observation_hour(observed_at: str) -> datetime:
    moment = datetime.fromisoformat(observed_at).astimezone(UTC) + timedelta(minutes=30)
    return moment.replace(minute=0, second=0, microsecond=0)


@dataclass
class Accuracy:
    n: int
    binary: float  # dry / not dry agreement with the observation
    exact3: float | None
    false_dry: float | None  # observed damp/wet but called dry
    false_wet: float | None  # observed dry but called damp/wet


def accuracy_vs_observations(index: Index, observations) -> dict[str, Accuracy]:
    pairs: dict[str, list[tuple[str, Reading]]] = defaultdict(list)
    for obs in observations:
        for source, reading in index.get((obs["crag"], observation_hour(obs["observed_at"])), {}).items():
            pairs[source].append((obs["state"], reading))
    out = {}
    for source, items in pairs.items():
        binary = sum((state == "dry") == reading.dry for state, reading in items) / len(items)
        full = [(state, reading) for state, reading in items if not reading.binary_only]
        not_dry = [reading for state, reading in items if state != "dry"]
        dry = [reading for state, reading in items if state == "dry"]
        out[source] = Accuracy(
            len(items),
            binary,
            sum(state == reading.state for state, reading in full) / len(full) if full else None,
            sum(r.dry for r in not_dry) / len(not_dry) if not_dry else None,
            sum(not r.dry for r in dry) / len(dry) if dry else None,
        )
    return out


# -- 7. scores ------------------------------------------------------------


def score_by_reference_state(
    index: Index, crags: dict[str, Crag], reference: str = "blocweather", daytime_only: bool = True
) -> dict[str, dict[str, tuple[float, int]]]:
    """{source: {reference state: (mean score, hours)}} for sources that publish an overall score."""
    sums: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(lambda: [0.0, 0]))
    for _, _, by_source in _eligible(index, crags, daytime_only):
        ref = by_source.get(reference)
        if ref is None:
            continue
        for source, reading in by_source.items():
            if source != reference and reading.score is not None:
                cell = sums[source][ref.state]
                cell[0] += reading.score
                cell[1] += 1
    return {s: {state: (total / n, n) for state, (total, n) in cells.items()} for s, cells in sums.items()}


def send_index_by_crag(
    index: Index, crags: dict[str, Crag], start: date, days: int, daytime_only: bool = True
) -> dict[str, tuple[float, int]]:
    """{crag: (mean SendTemps-style index, hours)} over the requested period."""
    end = start + timedelta(days=days)
    sums: dict[str, list[float | int]] = defaultdict(lambda: [0.0, 0])
    for crag, hour, by_source in _eligible(index, crags, daytime_only):
        if not start <= local_date(crag, hour) < end:
            continue
        reading = by_source.get("blocweather")
        if reading is None or reading.send_index is None:
            continue
        sums[crag.slug][0] += reading.send_index
        sums[crag.slug][1] += 1
    return {slug: (total / n, n) for slug, (total, n) in sums.items()}


def _sendtemps_band(index: float) -> str:
    if index < 90:
        return "PRIME"
    if index < 110:
        return "GOOD"
    if index < 130:
        return "ACCEPTABLE"
    return "GREASE"


ASSESSMENT_SOURCES = ("climbit", "beta_rocks", "blocweather", "climbingweather", "condicaster", "sendtemps")
CATEGORIES = ("Bad", "Questionable", "Decent", "Good")


@dataclass(frozen=True)
class Assessment:
    climbable: bool | None
    category: str | None
    raw: str


@dataclass
class ClimbabilityPair:
    a: str
    b: str
    hours: int
    agree: float
    a_share: float
    b_share: float
    category_hours: int
    category_agree: float | None


@dataclass
class AssessmentCounts:
    hours: int = 0
    assessed: int = 0
    climbable: int = 0
    categories: Counter = field(default_factory=Counter)


def _score_category(score: float | None) -> str | None:
    if score is None:
        return None
    if score < 1.5:
        return "Bad"
    if score < 3:
        return "Questionable"
    if score < 4:
        return "Decent"
    return "Good"


def _beta_categories(index: Index) -> dict[tuple[str, datetime], str]:
    categories = {}
    by_crag: dict[str, list[tuple[datetime, Reading]]] = defaultdict(list)
    for (slug, hour), by_source in index.items():
        reading = by_source.get("beta_rocks")
        if reading is not None:
            by_crag[slug].append((hour, reading))

    for readings in by_crag.values():
        readings.sort(key=lambda item: item[0])
        endpoints = []
        for hour, reading in readings:
            label = (reading.source_label or "").strip().casefold()
            if reading.state == "dry" or (reading.state == "damp" and label == "good"):
                endpoints.append((hour, "dry"))
            elif reading.state == "wet" or (reading.state == "damp" and label == "poor"):
                endpoints.append((hour, "wet"))
        for hour, reading in readings:
            if reading.state == "dry":
                categories[(reading.crag, hour)] = "Good"
            elif reading.state == "wet":
                categories[(reading.crag, hour)] = "Bad"
            elif (reading.source_label or "").strip().casefold() == "good":
                categories[(reading.crag, hour)] = "Good"
            elif (reading.source_label or "").strip().casefold() == "poor":
                categories[(reading.crag, hour)] = "Bad"
            else:
                distances = [
                    (abs((other_hour - hour).total_seconds()), state)
                    for other_hour, state in endpoints
                    if other_hour != hour
                ]
                nearest_distance = min((distance for distance, _ in distances), default=None)
                nearest_states = {
                    state for distance, state in distances if distance == nearest_distance
                }
                # Fair between dry and wet resolves toward the nearer endpoint; ties are conservative.
                categories[(reading.crag, hour)] = "Decent" if nearest_states == {"dry"} else "Questionable"
    return categories


def assessments(index: Index) -> dict[tuple[str, datetime], dict[str, Assessment]]:
    """Normalize each source's service-specific call without conflating its underlying metric."""
    out: dict[tuple[str, datetime], dict[str, Assessment]] = defaultdict(dict)
    beta_categories = _beta_categories(index)

    for key, by_source in index.items():
        for source, reading in by_source.items():
            if source == "climbit":
                raw = f"score {reading.score:.1f}/5" if reading.score is not None else "score unavailable"
                if reading.source_label:
                    raw += f"; {reading.source_label}"
                out[key][source] = Assessment(
                    reading.score >= 3 if reading.score is not None else None,
                    _score_category(reading.score),
                    raw,
                )
            elif source == "condicaster":
                out[key][source] = Assessment(
                    reading.score >= 3 if reading.score is not None else None,
                    _score_category(reading.score),
                    f"score {reading.score:.1f}/5" if reading.score is not None else "score unavailable",
                )
            elif source == "beta_rocks":
                out[key][source] = Assessment(
                    reading.dry,
                    beta_categories.get(key),
                    f"{reading.state}; label {reading.source_label or 'unavailable'}",
                )
            elif source == "blocweather":
                low, high = reading.wetness_min, reading.wetness_max
                if low is not None and high is not None:
                    climbable = low <= 0 and high <= 0.50
                    if low > 0 or high > 0.75:
                        category = "Bad"
                    elif high > 0.50:
                        category = "Questionable"
                    elif high >= 0.15:
                        category = "Decent"
                    else:
                        category = "Good"
                    mean = (low + high) / 2
                    raw = f"wetness {low * 100:.0f}-{high * 100:.0f}% (mean {mean * 100:.0f}%)"
                else:
                    climbable, category, raw = None, None, "wetness range unavailable"
                out[key][source] = Assessment(climbable, category, raw)
                if reading.send_index is not None:
                    index_value = reading.send_index
                    category = (
                        "Good" if index_value < 90 else "Decent" if index_value < 110
                        else "Questionable" if index_value < 130 else "Bad"
                    )
                    out[key]["sendtemps"] = Assessment(
                        index_value <= 129,
                        category,
                        f"temperature/humidity index {index_value:.1f}",
                    )
            elif source == "climbingweather":
                label = (reading.source_label or "").strip().casefold()
                category = {
                    "prime": "Good",
                    "good": "Good",
                    "fair": "Decent",
                    "iffy": "Questionable",
                    "skip": "Bad",
                }.get(label)
                out[key][source] = Assessment(
                    label in {"prime", "good", "fair"} if category is not None else None,
                    category,
                    f"label {reading.source_label}" if reading.source_label else "label unavailable",
                )

    return out


def climbability_agreement(
    calls: dict[tuple[str, datetime], dict[str, Assessment]],
    crags: dict[str, Crag],
    start: date,
    days: int,
    daytime_only: bool = True,
) -> list[ClimbabilityPair]:
    stats = []
    end = start + timedelta(days=days)
    for a, b in combinations(ASSESSMENT_SOURCES, 2):
        n = same = a_yes = b_yes = 0
        n_category = same_category = 0
        for (slug, hour), by_source in calls.items():
            crag = crags.get(slug)
            if (
                crag is None
                or not start <= local_date(crag, hour) < end
                or (daytime_only and not is_daytime(crag, hour))
            ):
                continue
            ca, cb = by_source.get(a), by_source.get(b)
            if ca is None or cb is None:
                continue
            if ca.category is not None and cb.category is not None:
                n_category += 1
                same_category += ca.category == cb.category
            if ca.climbable is not None and cb.climbable is not None:
                n += 1
                same += ca.climbable == cb.climbable
                a_yes += ca.climbable
                b_yes += cb.climbable
        if n:
            stats.append(
                ClimbabilityPair(
                    a,
                    b,
                    n,
                    same / n,
                    a_yes / n,
                    b_yes / n,
                    n_category,
                    same_category / n_category if n_category else None,
                )
            )
    return stats


def rain_to_climbable(
    calls: dict[tuple[str, datetime], dict[str, Assessment]],
    crags: dict[str, Crag],
    precipitation: dict[str, dict[datetime, float]],
    start: date,
    days: int,
    daytime_only: bool = True,
) -> dict[str, tuple[int, int, float | None]]:
    """Per service: (rain events with coverage, recovered events, mean hours to first climbable call)."""
    end = start + timedelta(days=days)
    events: dict[str, list[tuple[datetime, datetime]]] = {}
    for slug, hours in precipitation.items():
        crag = crags.get(slug)
        if crag is None:
            continue
        rainy = sorted(hour for hour, amount in hours.items() if amount > 0)
        groups: list[list[datetime]] = []
        for hour in rainy:
            if groups and hour - groups[-1][-1] == timedelta(hours=1):
                groups[-1].append(hour)
            else:
                groups.append([hour])
        events[slug] = [
            (group[0], group[-1])
            for group in groups
            if sum(hours[hour] for hour in group) >= RAIN_MM
        ]

    lags: dict[str, list[float]] = defaultdict(list)
    covered: Counter = Counter()
    all_events = sorted((slug, first, last) for slug, group in events.items() for first, last in group)
    for slug, first_rain, last_rain in all_events:
        crag = crags[slug]
        if not start <= local_date(crag, first_rain) < end:
            continue
        next_event = min(
            (first for other_slug, first, _ in all_events if other_slug == slug and first > last_rain),
            default=None,
        )
        limit = next_event or datetime.max.replace(tzinfo=UTC)
        after = sorted(
            (hour, by_source)
            for (call_slug, hour), by_source in calls.items()
            if call_slug == slug
            and hour > last_rain
            and hour < limit
            and (not daytime_only or is_daytime(crag, hour))
        )
        for source in ASSESSMENT_SOURCES:
            source_calls = [
                (hour, by_source[source].climbable)
                for hour, by_source in after
                if source in by_source and by_source[source].climbable is not None
            ]
            if not source_calls:
                continue
            covered[source] += 1
            first_yes = next((hour for hour, climbable in source_calls if climbable), None)
            if first_yes is not None:
                lags[source].append((first_yes - last_rain).total_seconds() / 3600)

    return {
        source: (
            covered[source],
            len(lags[source]),
            sum(lags[source]) / len(lags[source]) if lags[source] else None,
        )
        for source in ASSESSMENT_SOURCES
        if covered[source]
    }


# -- report --------------------------------------------------------------

LABELS = {
    "blocweather": "bloc",
    "beta_rocks": "beta",
    "climbingweather": "cw",
    "climbit": "climbit",
    "condicaster": "condi",
    "eight_a": "8a",
    "sendtemps": "SendTemps",
    "highset": "Highset",
}


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:.0f}%"


def assessment_counts(
    calls: dict[tuple[str, datetime], dict[str, Assessment]],
    crags: dict[str, Crag],
    start: date,
    days: int,
    daytime_only: bool = True,
) -> dict[str, AssessmentCounts]:
    end = start + timedelta(days=days)
    stats: dict[str, AssessmentCounts] = defaultdict(AssessmentCounts)
    for (slug, hour), by_source in calls.items():
        crag = crags.get(slug)
        if (
            crag is None
            or not start <= local_date(crag, hour) < end
            or (daytime_only and not is_daytime(crag, hour))
        ):
            continue
        for source, call in by_source.items():
            row = stats[source]
            row.hours += 1
            if call.climbable is not None:
                row.assessed += 1
                row.climbable += int(call.climbable)
            if call.category is not None:
                row.categories[call.category] += 1
    return stats


def service_context() -> tuple[list[str], list[str]]:
    niches = [
        "Climbit, CondiCaster and ClimbingWeather score general climbing conditions using weather factors. They are not direct rock-moisture forecasts; recent precipitation is considered, and their favorable scores are expected only when the moisture/rain inputs allow climbing.",
        "beta.rocks predicts regional wetness with a conditions label, hourly flags and hourly/daily dry windows.",
        "BlocWeather predicts rock saturation as best/worst cases (sun-exposed vs shaded conditions); its range is not a general climbing-quality score.",
        "Highset separates dryness and conditions scores; dryness also affects its conditions score. Data unavailable pending owner approval for manual capture.",
        "SendTemps uses temperature (°F) plus relative humidity and does not consider rock wetness; wet rock can still receive a favorable rating. The report derives this index from BlocWeather weather data.",
    ]
    parameters = [
        "CondiCaster: recent precipitation, humidity, dew point, temperature, radiation, wind, terrain, air-mass state and snow cover.",
        "Climbit: recent precipitation, temperature, humidity, wind speed, sunlight, shade, rock-drying conditions and rock type.",
        "ClimbingWeather: rain today/yesterday, temperature, wind, dew point and rock type.",
        "BlocWeather: worst case uses air temperature minus 2°C, lower-weighted wind, humidity and rock/dew-point difference; best case estimates rock temperature from air temperature, solar radiation and albedo, with wind, humidity and rock/dew-point difference.",
        "Highset dryness: forest canopy, surface/deep rock layers, Penman-equation evaporation (sun, wind, humidity), leaf cover, terrain and aspect. Conditions: humidity, temperature, wind, dew-point margin and dryness score. Unavailable pending owner approval.",
        "SendTemps: temperature (°F) + relative humidity.",
        "beta.rocks: described as Open-Meteo forecasts plus sun/shade calculations; further details not specified.",
    ]
    return niches, parameters


def format_report(
    readings: list[Reading],
    crags: list[Crag],
    precipitation: dict[str, dict[datetime, float]],
    observations,
    start: date,
    days: int,
    daytime_only: bool = True,
    daily: bool = False,
) -> str:
    by_slug = {c.slug: c for c in crags}
    index = build_index(readings)
    present = [s for s in SOURCES if any(r.source == s for r in readings)]
    lines: list[str] = []
    out = lines.append

    hours_label = "local climbing hours 08-18" if daytime_only else "all hours"
    out(f"Comparison of {len(by_slug)} crags, {hours_label}, days {start} .. {start + timedelta(days=days - 1)}")
    out("States: dry / damp / wet, derived per source (see climbcompare/normalize.py for the rules)")
    out("")
    calls = assessments(index)

    out("1. Source coverage and state distribution")
    out(f"   {'source':<16}{'crags':>6}{'hours':>7}   dry  damp   wet")
    distribution = state_distribution(index, by_slug, daytime_only)
    for source in present:
        counts = distribution.get(source, Counter())
        total = sum(counts.values())
        n_crags = len({r.crag for r in readings if r.source == source})
        shares = "  ".join(f"{_pct(counts[s] / total if total else None):>4}" for s in ("dry", "damp", "wet"))
        out(f"   {source:<16}{n_crags:>6}{total:>7}   {shares}")
    out("   Sources cover different crags and horizons, so shares are not directly comparable.")
    out("   beta.rocks beyond 24 h only gives dry / not dry (shown as damp); CondiCaster only reports rain (wet).")
    out("")

    out("2. Pairwise agreement (same crags and hours only)")
    out(f"   {'pair':<28}{'hours':>6}{'crags':>6}{'dry/not':>9}{'kappa':>7}{'3-state':>9}{'dry vs wet':>12}")
    for stat in pairwise(index, by_slug, daytime_only):
        kappa = "-" if stat.kappa is None else f"{stat.kappa:.2f}"
        out(
            f"   {stat.a + ' / ' + stat.b:<28}{stat.hours:>6}{stat.crags:>6}{_pct(stat.agree):>9}{kappa:>7}"
            f"{_pct(stat.exact3):>9}{_pct(stat.hard):>12}"
        )
    out("")

    table = dry_hours(index, by_slug, start, days, daytime_only)
    shares = crag_dry_share(table)
    out(f"3. Share of climbing hours called dry, per crag ({days} days)")
    out(f"   {'crag':<30}{'rock':<13}" + "".join(f"{LABELS[s]:>8}" for s in present) + f"{'spread':>8}")
    for crag in crags:
        row = shares.get(crag.slug)
        if not row:
            continue
        values = list(row.values())
        spread = f"{(max(values) - min(values)) * 100:.0f}" if len(values) > 1 else "-"
        out(
            f"   {crag.name:<30}{crag.rock:<13}"
            + "".join(f"{_pct(row.get(s)):>8}" for s in present)
            + f"{spread:>8}"
        )
    if daily:
        out("")
        out("   per day (dry hours / climbing hours):")
        for (slug, day), cells in sorted(table.items()):
            parts = "".join(
                f"{(str(cells[s][0]) + '/' + str(cells[s][1])) if s in cells else '-':>8}" for s in present
            )
            out(f"   {by_slug[slug].name:<30}{day}{parts}")
    out("")

    out("4. Crags with the most disagreement (share of source pairs that differ on dry / not dry)")
    for slug, n, share in contested(index, by_slug, daytime_only)[:8]:
        out(f"   {by_slug[slug].name:<30}{_pct(share):>6}   over {n} hours")
    out("")

    out(f"5. Rain recovery check: hours called dry within the recovery window after >= {RAIN_MM:g} mm")
    out(f"   (window {POROUS_RECOVERY_HOURS} h for {', '.join(sorted(POROUS_ROCK))}, else {OTHER_RECOVERY_HOURS} h;")
    out("   reference = BlocWeather hourly precipitation, so BlocWeather is not independent here)")
    recovery = rain_recovery(index, by_slug, precipitation, daytime_only)
    if recovery:
        for source in present:
            n, dry = recovery.get(source, (0, 0))
            out(f"   {source:<16}{n:>6} hours after rain, {_pct(dry / n if n else None):>5} called dry")
    else:
        out("   no hours fall inside a recovery window yet")
    out("")

    out("6. Accuracy against on-site observations")
    accuracy = accuracy_vs_observations(index, observations)
    if accuracy:
        out(f"   {'source':<16}{'n':>5}{'dry/not':>9}{'3-state':>9}{'false dry':>11}{'false wet':>11}")
        for source in present:
            if source in accuracy:
                a = accuracy[source]
                out(
                    f"   {source:<16}{a.n:>5}{_pct(a.binary):>9}{_pct(a.exact3):>9}"
                    f"{_pct(a.false_dry):>11}{_pct(a.false_wet):>11}"
                )
    else:
        out("   no matching observations yet (record some with `climbcompare observe <crag> dry|damp|wet`)")
    out("")

    out("7. Mean overall score (0-5) by BlocWeather rock state, same crags and hours")
    scores = score_by_reference_state(index, by_slug, daytime_only=daytime_only)
    if scores:
        out(f"   {'source':<16}{'bloc dry':>14}{'bloc damp':>14}{'bloc wet':>14}")
        for source in present:
            if source in scores:
                cells = "".join(
                    f"{(f'{scores[source][s][0]:.1f} (n={scores[source][s][1]})') if s in scores[source] else '-':>14}"
                    for s in ("dry", "damp", "wet")
                )
                out(f"   {source:<16}{cells}")
    else:
        out("   no overlapping scored hours")

    send_indices = send_index_by_crag(index, by_slug, start, days, daytime_only)
    if send_indices:
        out("")
        out(f"8. Mean SendTemps-style index from BlocWeather (temperature °F + relative humidity %, {days} days)")
        out("   bands: <90 PRIME, 90-109 GOOD, 110-129 ACCEPTABLE, >=130 GREASE")
        out(f"   {'crag':<30}{'index':>9}{'band':>14}{'hours':>8}")
        for crag in crags:
            if crag.slug in send_indices:
                mean, hours = send_indices[crag.slug]
                out(f"   {crag.name:<30}{mean:>9.1f}{_sendtemps_band(mean):>14}{hours:>8}")

    out("")
    out("9. Normalized calls and categories (higher category = better conditions)")
    out("   Climbable: Climbit/CondiCaster score >=3; beta.rocks inside a dry window;")
    out("   BlocWeather min wetness = 0 and max <=50%; ClimbingWeather Fair or better;")
    out("   Highset dryness >=80; SendTemps index <=129. Unknown/missing data is not a no-call.")
    out("   Climbit/CondiCaster score bands: 0-<1.5 Bad; 1.5-<3 Questionable; 3-<4 Decent; >=4 Good.")
    out("   beta.rocks Good=Good, Poor=Bad; dry windows=Good; Fair/damp resolves to Decent near Good or Questionable near Poor (ties/default Questionable).")
    out("   BlocWeather: Bad if min >0 or max >75%; Questionable if max >50%; Decent if max >=15%; else Good.")
    out("   ClimbingWeather: Prime/Good=Good, Fair=Decent, Iffy=Questionable, Skip=Bad.")
    out("   SendTemps: <90 Good, 90-109 Decent, 110-129 Questionable, >=130 Bad.")
    out(f"   {'service':<16}{'hours':>7}{'known':>7}{'climbable':>12}{'Bad':>6}{'Questionable':>14}{'Decent':>8}{'Good':>6}")
    counts = assessment_counts(calls, by_slug, start, days, daytime_only)
    for source in ASSESSMENT_SOURCES:
        row = counts.get(source)
        if row is None:
            continue
        assessed = row.assessed
        yes = row.climbable
        categories = row.categories
        out(
            f"   {LABELS[source]:<16}{row.hours:>7}{assessed:>7}"
            f"{_pct(yes / assessed if assessed else None):>12}"
            + "".join(f"{categories[category]:>6}" for category in CATEGORIES)
        )
    out("   Highset: unavailable pending owner approval for manual score capture (dryness >=80; conditions 0-25/26-50/51-75/76-100).")
    out("")

    out("10. Agreement and relative optimism on climbable/not climbable")
    out("    Same crag-hours only. Positive delta means the first service calls more hours climbable; this is relative, not accuracy.")
    paired = climbability_agreement(calls, by_slug, start, days, daytime_only)
    if paired:
        out(f"    {'pair':<30}{'hours':>7}{'binary':>8}{'cat n':>7}{'4-cat':>8}{'a yes':>8}{'b yes':>8}{'delta':>8}")
        for stat in paired:
            out(
                f"    {LABELS[stat.a] + ' / ' + LABELS[stat.b]:<30}{stat.hours:>7}"
                f"{_pct(stat.agree):>8}{stat.category_hours:>7}{_pct(stat.category_agree):>8}"
                f"{_pct(stat.a_share):>8}{_pct(stat.b_share):>8}"
                f"{(stat.a_share - stat.b_share) * 100:>7.0f}pp"
            )
    else:
        out("    no paired service calls yet")

    out("")
    out(f"11. Time from rain to first climbable call (contiguous hourly periods totaling >= {RAIN_MM:g} mm)")
    out("    Uses BlocWeather precipitation as the shared rain reference; time is from the last rainy hour.")
    lags = rain_to_climbable(calls, by_slug, precipitation, start, days, daytime_only)
    if lags:
        out(f"    {'service':<16}{'events covered':>16}{'recovered':>12}{'mean lag* (h)':>14}")
        for source in ASSESSMENT_SOURCES:
            if source not in lags:
                continue
            covered, recovered, mean = lags[source]
            out(
                f"    {LABELS[source]:<16}{covered:>16}{recovered:>12}"
                f"{(f'{mean:.1f}' if mean is not None else '-'):>14}"
            )
        out("    * mean among events followed by a climbable call")
    else:
        out("    no qualifying rain events with forecast coverage after the rain")

    niches, parameters = service_context()
    out("")
    out("12. What each service predicts")
    for item in niches:
        out(f"    - {item}")
    out("")
    out("    Reported parameters (not necessarily complete or independently verified):")
    for item in parameters:
        out(f"    - {item}")
    return "\n".join(lines)


def write_csv(path: str, readings: list[Reading], crags: list[Crag]) -> int:
    import csv

    by_slug = {c.slug: c for c in crags}
    with open(path, "w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            ["crag", "group", "rock", "source", "hour_utc", "local_date", "local_hour", "state", "binary_only", "sendtemps_index"]
        )
        for r in sorted(readings, key=lambda r: (r.crag, r.hour, r.source)):
            crag = by_slug[r.crag]
            local = r.hour.astimezone(_zone(crag.tz))
            writer.writerow(
                [
                    r.crag,
                    crag.group,
                    crag.rock,
                    r.source,
                    r.hour.strftime("%Y-%m-%dT%H:%MZ"),
                    local.date(),
                    local.hour,
                    r.state,
                    int(r.binary_only),
                    "" if r.send_index is None else f"{r.send_index:.1f}",
                ]
            )
    return len(readings)
