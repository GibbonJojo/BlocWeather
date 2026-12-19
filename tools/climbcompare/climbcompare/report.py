"""Interactive HTML report with Plotly (optional dependency: `uv pip install plotly`).

Overview charts: dry share, normalized category mix, climbability rates and agreement, and
time to the first climbable call after rain. The per-crag explorer shows precipitation,
dry/damp/wet states, normalized calls and source scores beside BlocWeather's modelled saturation.
"""

from __future__ import annotations

import html
from collections import defaultdict
from datetime import date, datetime, timedelta

import plotly.graph_objects as go
from plotly.subplots import make_subplots

from climbcompare import compare
from climbcompare.compare import LABELS, build_index, local_date
from climbcompare.normalize import HistoricalReading, SOURCES, Reading, is_daytime
from climbcompare.registry import Crag

STATE_COLORS = {"dry": "#43a047", "damp": "#fbc02d", "wet": "#1e66d0"}
STATE_INDEX = {"dry": 0, "damp": 1, "wet": 2}
STATE_SCALE = [
    [0, STATE_COLORS["dry"]],
    [1 / 3, STATE_COLORS["dry"]],
    [1 / 3, STATE_COLORS["damp"]],
    [2 / 3, STATE_COLORS["damp"]],
    [2 / 3, STATE_COLORS["wet"]],
    [1, STATE_COLORS["wet"]],
]
SOURCE_COLORS = {
    "blocweather": "#6d4c41",
    "beta_rocks": "#8e24aa",
    "climbingweather": "#00897b",
    "climbit": "#e53935",
    "condicaster": "#3949ab",
    "eight_a": "#f57c00",
    "sendtemps": "#546e7a",
}
ASSESSMENT_LABELS = {
    "climbit": "Climbit",
    "beta_rocks": "beta.rocks",
    "blocweather": "BlocWeather",
    "climbingweather": "ClimbingWeather",
    "condicaster": "CondiCaster",
    "sendtemps": "SendTemps",
    "eight_a": "8a.nu",
}
CATEGORY_COLORS = {"Bad": "#c62828", "Questionable": "#ef6c00", "Decent": "#f9a825", "Good": "#2e7d32"}
CONFIG = {"displaylogo": False}


def _local(crag: Crag, hour: datetime) -> datetime:
    return hour.astimezone(compare._zone(crag.tz)).replace(tzinfo=None)


def grid_figure(crags: list[Crag], shares: dict[str, dict[str, float]], present: list[str]) -> go.Figure:
    rows = [c for c in crags if c.slug in shares]
    z = [[(shares[c.slug][s] * 100 if s in shares[c.slug] else None) for s in present] for c in rows]
    text = [["" if v is None else f"{v:.0f}%" for v in row] for row in z]
    fig = go.Figure(
        go.Heatmap(
            z=z,
            x=[LABELS[s] for s in present],
            y=[f"{c.name} ({c.rock})" for c in rows],
            text=text,
            texttemplate="%{text}",
            colorscale="RdYlGn",
            zmin=0,
            zmax=100,
            xgap=2,
            ygap=2,
            hoverongaps=False,
            colorbar={"title": "% dry"},
            hovertemplate="%{y}<br>%{x}: %{text} of climbing hours dry<extra></extra>",
        )
    )
    fig.update_yaxes(autorange="reversed")
    fig.update_xaxes(side="top")
    fig.update_layout(height=120 + 24 * len(rows), margin={"l": 240, "t": 60, "r": 20, "b": 20})
    return fig


def normalized_agreement_figure(
    stats: list[compare.ClimbabilityPair], sources: list[str], metric: str
) -> go.Figure:
    labels = [ASSESSMENT_LABELS[source] for source in sources]
    values = [[None] * len(sources) for _ in sources]
    text = [[""] * len(sources) for _ in sources]
    details = [[""] * len(sources) for _ in sources]
    by_pair = {(stat.a, stat.b): stat for stat in stats}
    for i, a in enumerate(sources):
        for j, b in enumerate(sources):
            if i == j:
                continue
            stat = by_pair.get((a, b)) or by_pair.get((b, a))
            if stat is None:
                continue
            if metric == "binary":
                value, n = stat.agree, stat.hours
                first_share, second_share = stat.a_share, stat.b_share
                if stat.a != a:
                    first_share, second_share = second_share, first_share
                details[i][j] = (
                    f"{labels[i]} vs {labels[j]}<br>Binary agreement: {value:.0%} (n={n})"
                    f"<br>Climbable share: {first_share:.0%} vs {second_share:.0%}"
                    f"<br>Share difference: {(first_share - second_share) * 100:+.0f} pp"
                )
            else:
                value, n = stat.category_agree, stat.category_hours
                details[i][j] = (
                    f"{labels[i]} vs {labels[j]}<br>Exact category agreement: "
                    f"{value:.0%} (n={n})" if value is not None
                    else f"{labels[i]} vs {labels[j]}<br>No shared category values"
                )
            values[i][j] = value
            text[i][j] = f"{value:.0%}" if value is not None else ""
    fig = go.Figure(
        go.Heatmap(
            z=values,
            x=labels,
            y=labels,
            text=text,
            texttemplate="%{text}",
            customdata=details,
            colorscale="RdYlGn",
            zmin=0,
            zmax=1,
            xgap=2,
            ygap=2,
            hoverongaps=False,
            colorbar={"title": "agreement"},
            hovertemplate="%{customdata}<extra></extra>",
        )
    )
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(height=420, margin={"l": 135, "t": 20, "r": 20, "b": 70})
    return fig


def category_mix_figure(stats: dict[str, compare.AssessmentCounts], sources: list[str]) -> go.Figure:
    labels = [ASSESSMENT_LABELS[source] for source in sources]
    totals = [sum(stats[source].categories.values()) for source in sources]
    fig = go.Figure(
        [
            go.Bar(
                name=category,
                x=labels,
                y=[
                    stats[source].categories[category] / total * 100 if total else 0
                    for source, total in zip(sources, totals)
                ],
                text=[
                    f"{stats[source].categories[category] / total:.0%}"
                    if total and stats[source].categories[category] / total >= 0.1
                    else ""
                    for source, total in zip(sources, totals)
                ],
                customdata=[
                    [stats[source].categories[category], total]
                    for source, total in zip(sources, totals)
                ],
                marker_color=CATEGORY_COLORS[category],
                hovertemplate=(
                    "%{x}: " + category + " %{y:.0f}%"
                    "<br>%{customdata[0]} of %{customdata[1]} categorized hours<extra></extra>"
                ),
            )
            for category in compare.CATEGORIES
        ]
    )
    fig.update_layout(
        barmode="stack",
        height=390,
        margin={"l": 25, "t": 25, "r": 20, "b": 90},
        legend={"orientation": "h", "y": 1.12},
    )
    fig.update_yaxes(title="Share of categorized hours", range=[0, 100], ticksuffix="%")
    fig.update_xaxes(tickangle=-20)
    return fig


def climbable_share_figure(stats: dict[str, compare.AssessmentCounts], sources: list[str]) -> go.Figure:
    sources = [source for source in sources if stats[source].assessed]
    sources = sorted(sources, key=lambda source: stats[source].climbable / stats[source].assessed, reverse=True)
    labels = [ASSESSMENT_LABELS[source] for source in sources]
    shares = [stats[source].climbable / stats[source].assessed * 100 for source in sources]
    fig = go.Figure(
        go.Bar(
            x=shares,
            y=labels,
            orientation="h",
            marker_color=[SOURCE_COLORS[source] for source in sources],
            text=[
                f"{stats[source].climbable}/{stats[source].assessed}"
                for source in sources
            ],
            customdata=[[stats[source].climbable, stats[source].assessed] for source in sources],
            hovertemplate=(
                "%{y}: %{x:.0f}% called climbable"
                "<br>%{customdata[0]} of %{customdata[1]} assessed hours<extra></extra>"
            ),
        )
    )
    fig.update_xaxes(title="Share called climbable", range=[0, 100], ticksuffix="%")
    fig.update_layout(height=max(300, 58 * len(sources)), margin={"l": 155, "t": 20, "r": 35, "b": 50})
    return fig


def history_climbability_figure(
    daily_stats: dict[date, dict[str, compare.AssessmentCounts]], sources: list[str]
) -> go.Figure:
    dates = sorted(daily_stats)
    fig = go.Figure()
    for source in sources:
        rows = [daily_stats[day].get(source, compare.AssessmentCounts()) for day in dates]
        fig.add_trace(
            go.Scatter(
                name=ASSESSMENT_LABELS[source],
                x=[day.isoformat() for day in dates],
                y=[row.climbable / row.assessed * 100 if row.assessed else None for row in rows],
                customdata=[[row.climbable, row.assessed] for row in rows],
                mode="lines+markers",
                marker_color=SOURCE_COLORS[source],
                hovertemplate="%{x}<br>%{y:.0f}% climbable (%{customdata[0]}/%{customdata[1]})<extra>%{fullData.name}</extra>",
            )
        )
    fig.update_yaxes(title="Share called climbable", range=[0, 100], ticksuffix="%")
    fig.update_layout(
        height=420,
        margin={"l": 70, "t": 20, "r": 20, "b": 65},
        legend={"orientation": "h", "y": -0.25},
    )
    return fig


def _record_assessment(stats: dict[str, compare.AssessmentCounts], source: str, call: compare.Assessment) -> None:
    row = stats[source]
    row.hours += 1
    if call.climbable is not None:
        row.assessed += 1
        row.climbable += int(call.climbable)
    if call.category is not None:
        row.categories[call.category] += 1


def _history_stats(
    vintages: list[HistoricalReading], crags: list[Crag], daytime_only: bool
) -> tuple[
    dict[str, compare.AssessmentCounts],
    dict[date, dict[str, compare.AssessmentCounts]],
    dict[str, compare.AssessmentCounts],
    dict[tuple[str, datetime], dict[str, compare.Assessment]],
    list[HistoricalReading],
]:
    crags_by_slug = {crag.slug: crag for crag in crags}
    by_snapshot: dict[int, list[HistoricalReading]] = defaultdict(list)
    for vintage in vintages:
        by_snapshot[vintage.snapshot_id].append(vintage)

    vintage_stats: dict[str, compare.AssessmentCounts] = defaultdict(compare.AssessmentCounts)
    daily_stats: dict[date, dict[str, compare.AssessmentCounts]] = defaultdict(
        lambda: defaultdict(compare.AssessmentCounts)
    )
    for entries in by_snapshot.values():
        snapshot_calls = compare.assessments(build_index([entry.reading for entry in entries]))
        issue_day = entries[0].taken_at.date()
        for (slug, hour), by_source in snapshot_calls.items():
            crag = crags_by_slug.get(slug)
            if crag is None or (daytime_only and not is_daytime(crag, hour)):
                continue
            for source, call in by_source.items():
                if source not in compare.ASSESSMENT_SOURCES:
                    continue
                _record_assessment(vintage_stats, source, call)
                _record_assessment(daily_stats[issue_day], source, call)

    selected: dict[tuple[str, str, datetime], HistoricalReading] = {}
    for vintage in vintages:
        reading = vintage.reading
        if vintage.taken_at >= reading.hour + timedelta(hours=1):
            continue
        crag = crags_by_slug.get(reading.crag)
        if crag is None or (daytime_only and not is_daytime(crag, reading.hour)):
            continue
        key = (reading.source, reading.crag, reading.hour)
        current = selected.get(key)
        if current is None or (vintage.taken_at, vintage.snapshot_id) > (current.taken_at, current.snapshot_id):
            selected[key] = vintage

    unique_vintages = list(selected.values())
    unique_calls = compare.assessments(build_index([vintage.reading for vintage in unique_vintages]))
    unique_stats: dict[str, compare.AssessmentCounts] = defaultdict(compare.AssessmentCounts)
    for by_source in unique_calls.values():
        for source, call in by_source.items():
            if source in compare.ASSESSMENT_SOURCES:
                _record_assessment(unique_stats, source, call)

    return vintage_stats, daily_stats, unique_stats, unique_calls, unique_vintages


def rain_to_climbable_figure(
    stats: dict[str, tuple[int, int, float | None]], sources: list[str]
) -> go.Figure:
    sources = [source for source in sources if stats[source][2] is not None]
    sources.sort(key=lambda source: stats[source][2], reverse=True)
    labels = [ASSESSMENT_LABELS[source] for source in sources]
    means = [stats[source][2] for source in sources]
    fig = go.Figure(
        go.Bar(
            x=means,
            y=labels,
            orientation="h",
            marker_color=[SOURCE_COLORS[source] for source in sources],
            text=[f"{stats[source][2]:.1f} h ({stats[source][1]}/{stats[source][0]})" for source in sources],
            customdata=[[stats[source][1], stats[source][0]] for source in sources],
            hovertemplate=(
                "%{y}: mean %{x:.1f} h among recovered events"
                "<br>Recovered %{customdata[0]} of %{customdata[1]} events<extra></extra>"
            ),
        )
    )
    fig.update_xaxes(title="Hours after last rainy hour")
    fig.update_layout(height=max(280, 52 * len(sources)), margin={"l": 155, "t": 20, "r": 35, "b": 50})
    return fig


def normalization_notes() -> str:
    niches, parameters = compare.service_context()
    rules = [
        "Climbit / CondiCaster: >=3 is climbable; score bands are <1.5 Bad, 1.5-<3 Questionable, 3-<4 Decent, >=4 Good.",
        "beta.rocks: dry-window hours are climbable; Good label is Good, Poor is Bad. Fair/damp is split by nearest Good/Poor hour; ties or no endpoint default to Questionable.",
        "BlocWeather: climbable only when min wetness is 0 and max <=50%. Bad if min >0 or max >75%, Questionable if max >50%, Decent if max >=15%, otherwise Good.",
        "ClimbingWeather: Prime/Good=Good, Fair=Decent, Iffy=Questionable, Skip=Bad; Fair or better is climbable.",
        "Highset: dryness >=80 is climbable; Conditions Score bands are 0-25 Bad, 26-50 Questionable, 51-75 Decent, 76-100 Good. Unavailable pending owner approval.",
        "SendTemps: <=129 is climbable; <90 Good, 90-109 Decent, 110-129 Questionable, >=130 Bad. It does not assess rock wetness.",
    ]
    rule_rows = "".join(f"<li>{html.escape(item)}</li>" for item in rules)
    niche_rows = "".join(f"<li>{html.escape(item)}</li>" for item in niches)
    parameter_rows = "".join(f"<li>{html.escape(item)}</li>" for item in parameters)
    return (
        "<p class='note'><strong>Highset:</strong> unavailable pending owner approval for manual score capture.</p>"
        "<details><summary>Normalization rules and service details</summary>"
        "<p class='note'>Categories are ordinal comparison conventions, not calibrated probabilities. "
        "Unknown values are omitted; comparisons use matching crag-hours.</p>"
        f"<h3>Rules</h3><ul>{rule_rows}</ul>"
        f"<h3>Service niches</h3><ul>{niche_rows}</ul>"
        "<details><summary>Reported inputs (details may be incomplete)</summary>"
        f"<ul>{parameter_rows}</ul></details></details>"
    )


def crag_figure(
    crag: Crag,
    hours: dict[datetime, dict[str, Reading]],
    calls: dict[tuple[str, datetime], dict[str, compare.Assessment]],
    precipitation: dict[datetime, float],
    saturation: dict[datetime, tuple[float, float]],
    start: date,
    days: int,
) -> go.Figure | None:
    end = start + timedelta(days=days)
    hours = {h: r for h, r in hours.items() if start <= local_date(crag, h) < end}
    if not hours:
        return None
    first, last = min(hours), max(hours)
    axis = [first + timedelta(hours=k) for k in range(int((last - first).total_seconds() // 3600) + 1)]
    xs = [_local(crag, h) for h in axis]
    present = [s for s in SOURCES if any(s in by_source for by_source in hours.values())]

    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        row_heights=[0.18, 0.42, 0.40],
        vertical_spacing=0.04,
        specs=[[{}], [{}], [{"secondary_y": True}]],
    )

    rain = [(h, mm) for h, mm in sorted(precipitation.items()) if start <= local_date(crag, h) < end]
    fig.add_trace(
        go.Bar(
            x=[_local(crag, h) for h, _ in rain],
            y=[mm for _, mm in rain],
            marker_color="#1e66d0",
            width=3600 * 1000 * 0.9,
            name="precipitation",
            showlegend=False,
            hovertemplate="%{x|%a %H:%M}: %{y:.1f} mm<extra></extra>",
        ),
        row=1,
        col=1,
    )
    fig.update_yaxes(title_text="rain mm/h", row=1, col=1)

    z, text = [], []
    for source in present:
        z_row, text_row = [], []
        for h in axis:
            reading = hours.get(h, {}).get(source)
            if reading is None:
                z_row.append(None)
                text_row.append("")
                continue
            note = (
                f", score {reading.score:.1f}"
                if reading.score is not None and source not in {"climbit", "condicaster"}
                else ""
            )
            if reading.send_index is not None:
                note += f", SendTemps-style index {reading.send_index:.1f}"
            if reading.binary_only:
                note += " (dry / not dry only)"
            call = calls.get((crag.slug, h), {}).get(source)
            if call is not None:
                status = "yes" if call.climbable else "no" if call.climbable is not None else "unknown"
                note += f", {html.escape(call.raw)}, normalized {call.category or 'unknown'}, climbable {status}"
            if source == "blocweather":
                sendtemps = calls.get((crag.slug, h), {}).get("sendtemps")
                if sendtemps is not None:
                    status = "yes" if sendtemps.climbable else "no"
                    note += f", SendTemps {sendtemps.category}, climbable {status}"
            z_row.append(STATE_INDEX[reading.state])
            text_row.append(f"{LABELS[source]}: {reading.state}{note}")
        z.append(z_row)
        text.append(text_row)
    fig.add_trace(
        go.Heatmap(
            z=z,
            x=xs,
            y=[LABELS[s] for s in present],
            text=text,
            colorscale=STATE_SCALE,
            zmin=0,
            zmax=2,
            showscale=False,
            xgap=1,
            ygap=3,
            hoverongaps=False,
            hovertemplate="%{text}<br>%{x|%a %d %b %H:%M} local<extra></extra>",
        ),
        row=2,
        col=1,
    )
    fig.update_yaxes(autorange="reversed", row=2, col=1)

    band = [(h, saturation[h]) for h in axis if h in saturation]
    if band:
        bx = [_local(crag, h) for h, _ in band]
        fig.add_trace(
            go.Scatter(x=bx, y=[hi for _, (lo, hi) in band], mode="lines", line={"width": 0}, showlegend=False,
                       hoverinfo="skip"),
            row=3, col=1, secondary_y=True,
        )
        fig.add_trace(
            go.Scatter(x=bx, y=[lo for _, (lo, hi) in band], mode="lines", line={"width": 0}, fill="tonexty",
                       fillcolor="rgba(109,76,65,0.25)", name="BlocWeather saturation (min-max, right axis)",
                       hoverinfo="skip"),
            row=3, col=1, secondary_y=True,
        )
    for source in present:
        points = [(h, hours[h][source].score) for h in axis if source in hours.get(h, {}) and hours[h][source].score is not None]
        if points:
            fig.add_trace(
                go.Scatter(
                    x=[_local(crag, h) for h, _ in points],
                    y=[score for _, score in points],
                    mode="lines+markers",
                    marker={"size": 4},
                    line={"color": SOURCE_COLORS[source]},
                    name=f"{LABELS[source]} score (left axis)",
                    hovertemplate=f"{LABELS[source]}: %{{y:.1f}}<extra></extra>",
                ),
                row=3, col=1, secondary_y=False,
            )
    fig.update_yaxes(title_text="score 0-5", range=[0, 5.2], row=3, col=1, secondary_y=False)
    fig.update_yaxes(title_text="saturation", range=[0, 1.05], row=3, col=1, secondary_y=True, showgrid=False)
    fig.update_layout(
        height=700,
        margin={"l": 70, "r": 70, "t": 30, "b": 40},
        legend={"orientation": "h", "y": -0.08},
        hovermode="closest",
    )
    return fig


def _section(title: str, note: str, fig: go.Figure, div_id: str, first: bool, cdn: bool) -> str:
    plotlyjs = "cdn" if cdn else True
    body = fig.to_html(full_html=False, include_plotlyjs=plotlyjs if first else False, div_id=div_id, config=CONFIG)
    return f"<section><h2>{html.escape(title)}</h2><p class='note'>{note}</p>{body}</section>"


PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>climbcompare report</title>
<style>
body {{ font-family: system-ui, sans-serif; margin: 0 auto; max-width: 1200px; padding: 1rem 1.5rem 4rem; color: #222; }}
h1 {{ margin-bottom: .2rem; }} h2 {{ margin-top: 2.5rem; border-bottom: 1px solid #ddd; padding-bottom: .2rem; }}
.note {{ color: #555; max-width: 70rem; }} .swatch {{ display: inline-block; width: .9rem; height: .9rem; vertical-align: middle; margin: 0 .2rem 0 .8rem; }}
select {{ font-size: 1rem; padding: .3rem; }}
details {{ margin: .8rem 0 1.5rem; }}
summary {{ cursor: pointer; font-weight: 600; }}
</style></head><body>
<h1>Climbing condition forecasts compared</h1>
<p class="note">{summary}</p>
{normalization_notes}
{sections}
<h2>Crag explorer</h2>
<p class="note">Top: OpenMeteos hourly precipitation. Middle: state per source. Bottom: the services' own scores (left axis)
and BlocWeather's modelled rock saturation range (right axis). BlocWeather hover details include the SendTemps-style index
(temperature °F + relative humidity %) and each available service's normalized category and climbable call. Times are crag-local.</p>
<p><label>Crag <select id="crag-select" onchange="showCrag(this.value)">{options}</select></label></p>
{crag_boxes}
<script>
function showCrag(id) {{
  document.querySelectorAll('.crag-box').forEach(function (b) {{ b.style.display = 'none'; }});
  document.getElementById('box-' + id).style.display = 'block';
  var graph = document.getElementById('fig-' + id);
  if (graph && window.Plotly) {{ Plotly.Plots.resize(graph); }}
}}
showCrag(document.getElementById('crag-select').value);
</script>
</body></html>
"""


HISTORY_PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>ClimbCompare forecast history</title>
<style>
body {{ font-family: system-ui, sans-serif; margin: 0 auto; max-width: 1200px; padding: 1rem 1.5rem 4rem; color: #222; }}
h1 {{ margin-bottom: .2rem; }} h2 {{ margin-top: 2.5rem; border-bottom: 1px solid #ddd; padding-bottom: .2rem; }}
.note {{ color: #555; max-width: 70rem; }} details {{ margin: .8rem 0 1.5rem; }}
summary {{ cursor: pointer; font-weight: 600; }} table {{ border-collapse: collapse; width: 100%; }}
th, td {{ border-bottom: 1px solid #ddd; padding: .5rem; text-align: left; }}
</style></head><body>
<h1>Climbing forecast history</h1>
<p class="note">{summary}</p>
{normalization_notes}
{coverage}
{sections}
</body></html>
"""


def build_html(
    readings: list[Reading],
    crags: list[Crag],
    precipitation: dict[str, dict[datetime, float]],
    saturation: dict[str, dict[datetime, tuple[float, float]]],
    start: date,
    days: int,
    daytime_only: bool = True,
    cdn: bool = False,
) -> str:
    by_slug = {c.slug: c for c in crags}
    index = build_index(readings)
    calls = compare.assessments(index)
    present = [s for s in SOURCES if any(r.source == s for r in readings)]
    hours_label = "local climbing hours 08-18" if daytime_only else "all hours"

    dry_table = compare.dry_hours(index, by_slug, start, days, daytime_only)
    sections = [
        _section(
            "Share of hours called dry",
            f"Per crag and source, {hours_label}, {start} for {days} days. Blank = the source does not cover the crag.",
            grid_figure(crags, compare.crag_dry_share(dry_table), present),
            "fig-grid",
            True,
            cdn,
        ),
    ]

    assessment_stats = compare.assessment_counts(calls, by_slug, start, days, daytime_only)
    category_sources = [
        source for source in compare.ASSESSMENT_SOURCES
        if source in assessment_stats and sum(assessment_stats[source].categories.values()) > 0
    ]
    if category_sources:
        sections.append(
            _section(
                "Normalized category mix",
                "Share of each service's categorized hours in Bad, Questionable, Decent or Good. Hover for counts; "
                "missing categories and hours are not inferred.",
                category_mix_figure(assessment_stats, category_sources),
                "fig-category-mix",
                False,
                cdn,
            )
        )

    climbable_sources = [
        source for source in compare.ASSESSMENT_SOURCES
        if source in assessment_stats and assessment_stats[source].assessed
    ]
    if climbable_sources:
        sections.append(
            _section(
                "Climbable calls by service",
                "Share of assessed climbing hours each service calls climbable, sorted most to least optimistic. "
                "Coverage differs; use the matched-hour agreement graphs below for direct comparisons.",
                climbable_share_figure(assessment_stats, climbable_sources),
                "fig-climbable-share",
                False,
                cdn,
            )
        )

    paired = compare.climbability_agreement(calls, by_slug, start, days, daytime_only)
    paired_sources = [
        source for source in climbable_sources
        if any(stat.a == source or stat.b == source for stat in paired)
    ]
    if paired:
        sections.append(
            _section(
                "Agreement between sources (normalized climbability)",
                "Exact agreement on climbable/not climbable calls, using only shared crag-hours. "
                "Hover for sample size and each service's climbable share; a higher share means a more optimistic call.",
                normalized_agreement_figure(paired, paired_sources, "binary"),
                "fig-climbability-agreement",
                False,
                cdn,
            )
        )
        if any(stat.category_agree is not None for stat in paired):
            sections.append(
                _section(
                    "Agreement on normalized categories",
                    "Exact Bad/Questionable/Decent/Good agreement on shared crag-hours. This treats the four categories as ordinal labels, not calibrated scores.",
                    normalized_agreement_figure(paired, paired_sources, "category"),
                    "fig-category-agreement",
                    False,
                    cdn,
                )
            )

    rain_lags = compare.rain_to_climbable(calls, by_slug, precipitation, start, days, daytime_only)
    recovered_sources = [
        source for source in compare.ASSESSMENT_SOURCES
        if source in rain_lags and rain_lags[source][2] is not None
    ]
    if recovered_sources:
        sections.append(
            _section(
                "Time to climbable after rain",
                f"Mean hours from the last rainy hour to the first climbable call, among recovered events. "
                f"Rain events total at least {compare.RAIN_MM:g} mm; labels show recovered / covered events. "
                "Rain reference is OpenMeteo.",
                rain_to_climbable_figure(rain_lags, recovered_sources),
                "fig-rain-to-climbable",
                False,
                cdn,
            )
        )

    by_crag: dict[str, dict[datetime, dict[str, Reading]]] = defaultdict(dict)
    for (slug, hour), by_source in index.items():
        by_crag[slug][hour] = by_source
    options, boxes = [], []
    for crag in crags:
        fig = crag_figure(
            crag,
            by_crag.get(crag.slug, {}),
            calls,
            precipitation.get(crag.slug, {}),
            saturation.get(crag.slug, {}),
            start,
            days,
        )
        if fig is None:
            continue
        options.append(f"<option value='{crag.slug}'>{html.escape(crag.name)} ({crag.country}, {crag.rock})</option>")
        body = fig.to_html(full_html=False, include_plotlyjs=False, div_id=f"fig-{crag.slug}", config=CONFIG)
        boxes.append(f"<div class='crag-box' id='box-{crag.slug}' style='display:none'>{body}</div>")

    summary = (
        f""
    )
    return PAGE.format(
        summary=html.escape(summary),
        dry=STATE_COLORS["dry"],
        damp=STATE_COLORS["damp"],
        wet=STATE_COLORS["wet"],
        sections="\n".join(sections),
        options="".join(options),
        normalization_notes=normalization_notes(),
        crag_boxes="\n".join(boxes),
    )


def build_history_html(
    vintages: list[HistoricalReading],
    crags: list[Crag],
    daytime_only: bool = True,
    cdn: bool = False,
) -> str:
    if not vintages:
        raise ValueError("no forecast history is available")

    vintage_stats, daily_stats, unique_stats, unique_calls, unique_vintages = _history_stats(
        vintages, crags, daytime_only
    )
    sources = [
        source for source in compare.ASSESSMENT_SOURCES
        if vintage_stats[source].assessed or sum(vintage_stats[source].categories.values())
    ]
    unique_sources = [
        source for source in compare.ASSESSMENT_SOURCES
        if unique_stats[source].assessed or sum(unique_stats[source].categories.values())
    ]
    issue_times = [vintage.taken_at for vintage in vintages]
    hours_label = "local climbing hours 08-18" if daytime_only else "all hours"
    summary = (
        f"{len(vintages):,} forecast-hour vintage records from {min(issue_times):%Y-%m-%d %H:%M} UTC "
        f"through {max(issue_times):%Y-%m-%d %H:%M} UTC; {len(unique_vintages):,} latest-per-valid-hour records; "
        f"statistics use {hours_label}."
    )

    coverage_rows = []
    coverage_sources = [
        source for source in SOURCES
        if any(vintage.reading.source == source for vintage in vintages)
    ]
    if any(vintage.reading.send_index is not None for vintage in vintages):
        coverage_sources.append("sendtemps")
    for source in coverage_sources:
        if source == "sendtemps":
            records = [
                vintage for vintage in vintages
                if vintage.reading.source == "blocweather" and vintage.reading.send_index is not None
            ]
        else:
            records = [vintage for vintage in vintages if vintage.reading.source == source]
        if not records:
            continue
        unique_hours = set()
        for vintage in unique_vintages:
            reading = vintage.reading
            if source == "sendtemps" and reading.source == "blocweather" and reading.send_index is not None:
                unique_hours.add((reading.crag, reading.hour))
            elif reading.source == source:
                unique_hours.add((reading.crag, reading.hour))
        coverage_rows.append(
            "<tr>"
            f"<td>{html.escape(ASSESSMENT_LABELS[source])}</td>"
            f"<td>{len({vintage.snapshot_id for vintage in records}):,}</td>"
            f"<td>{len(records):,}</td>"
            f"<td>{len(unique_hours):,}</td>"
            f"<td>{min(vintage.taken_at for vintage in records):%Y-%m-%d}</td>"
            f"<td>{max(vintage.taken_at for vintage in records):%Y-%m-%d}</td>"
            "</tr>"
        )
    coverage = (
        "<h2>History coverage</h2><table><thead><tr>"
        "<th>Service</th><th>Snapshots</th><th>Vintage records</th><th>Unique valid hours</th>"
        "<th>First snapshot</th><th>Last snapshot</th></tr></thead><tbody>"
        + "".join(coverage_rows)
        + "</tbody></table><p class='note'>A vintage record is one service prediction for one crag-hour in a stored snapshot. "
        "The unique-valid-hour view selects the latest snapshot issued before that valid hour ends. "
        "Vintages describe forecast outputs, not observed accuracy; repeated forecasts are intentionally counted "
        "in the vintage view and should not be read as independent weather events.</p>"
    )

    sections = []
    if sources:
        sections.extend(
            [
                _section(
                    "Normalized category mix — every vintage",
                    "Each stored forecast version contributes its covered climbing hours. Repeated predictions for the same valid hour are retained.",
                    category_mix_figure(vintage_stats, sources),
                    "fig-history-vintage-categories",
                    True,
                    cdn,
                ),
                _section(
                    "Climbable share — every vintage",
                    "Share of assessed forecast-hour records called climbable, including revisions in later snapshots.",
                    climbable_share_figure(vintage_stats, sources),
                    "fig-history-vintage-climbable",
                    False,
                    cdn,
                ),
            ]
        )
    if daily_stats and sources:
        sections.append(
            _section(
                "Climbability by snapshot date",
                "Daily share called climbable among that day's stored forecast vintages. Collection frequency and forecast coverage vary by service.",
                history_climbability_figure(daily_stats, sources),
                "fig-history-vintage-trend",
                False,
                cdn,
            )
        )
    if unique_sources:
        sections.extend(
            [
                _section(
                    "Normalized category mix — latest per valid hour",
                    "For each service, crag and valid hour, retain only the latest forecast snapshot issued before that hour ends.",
                    category_mix_figure(unique_stats, unique_sources),
                    "fig-history-unique-categories",
                    False,
                    cdn,
                ),
                _section(
                    "Climbable share — latest per valid hour",
                    "A de-duplicated view so a valid hour contributes at most once per service and crag.",
                    climbable_share_figure(unique_stats, unique_sources),
                    "fig-history-unique-climbable",
                    False,
                    cdn,
                ),
            ]
        )
        by_slug = {crag.slug: crag for crag in crags}
        hours = [
            local_date(by_slug[slug], hour)
            for slug, hour in unique_calls
            if slug in by_slug
        ]
        if hours:
            start = min(hours)
            days = (max(hours) - start).days + 1
            paired = compare.climbability_agreement(unique_calls, by_slug, start, days, daytime_only)
            paired_sources = [
                source for source in unique_sources
                if any(stat.a == source or stat.b == source for stat in paired)
            ]
            if paired:
                sections.append(
                    _section(
                        "Agreement — latest per valid hour",
                        "Exact agreement on normalized climbable/not-climbable calls, using only shared crag-hours. "
                        "This compares one forecast per valid hour, not every revision.",
                        normalized_agreement_figure(paired, paired_sources, "binary"),
                        "fig-history-agreement",
                        False,
                        cdn,
                    )
                )
                if any(stat.category_agree is not None for stat in paired):
                    sections.append(
                        _section(
                            "Category agreement — latest per valid hour",
                            "Exact Bad/Questionable/Decent/Good agreement on shared crag-hours.",
                            normalized_agreement_figure(paired, paired_sources, "category"),
                            "fig-history-category-agreement",
                            False,
                            cdn,
                        )
                    )

    return HISTORY_PAGE.format(
        summary=html.escape(summary),
        normalization_notes=normalization_notes(),
        coverage=coverage,
        sections="\n".join(sections),
    )
