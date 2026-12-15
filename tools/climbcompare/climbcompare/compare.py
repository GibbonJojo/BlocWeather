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
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import cache
from itertools import combinations
from zoneinfo import ZoneInfo

from climbcompare.normalize import SOURCES, Reading, is_daytime
from climbcompare.registry import Crag

RAIN_MM = 1.0  # rain within the recovery window that makes "dry" suspicious
POROUS_ROCK = {"sandstone", "gritstone", "conglomerate"}
POROUS_RECOVERY_HOURS = 24
OTHER_RECOVERY_HOURS = 6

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


def recovery_hours(crag: Crag) -> int:
    return POROUS_RECOVERY_HOURS if crag.rock in POROUS_ROCK else OTHER_RECOVERY_HOURS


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


# -- report --------------------------------------------------------------

LABELS = {"blocweather": "bloc", "beta_rocks": "beta", "climbingweather": "cw", "climbit": "climbit", "condicaster": "cond", "eight_a": "8a"}


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:.0f}%"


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
    return "\n".join(lines)


def write_csv(path: str, readings: list[Reading], crags: list[Crag]) -> int:
    import csv

    by_slug = {c.slug: c for c in crags}
    with open(path, "w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["crag", "group", "rock", "source", "hour_utc", "local_date", "local_hour", "state", "binary_only"])
        for r in sorted(readings, key=lambda r: (r.crag, r.hour, r.source)):
            crag = by_slug[r.crag]
            local = r.hour.astimezone(_zone(crag.tz))
            writer.writerow(
                [r.crag, crag.group, crag.rock, r.source, r.hour.strftime("%Y-%m-%dT%H:%MZ"), local.date(), local.hour, r.state, int(r.binary_only)]
            )
    return len(readings)
