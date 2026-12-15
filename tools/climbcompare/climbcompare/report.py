"""Interactive HTML report with Plotly (optional dependency: `uv pip install plotly`).

Overview charts: dry share per crag and source, agreement between sources, rain-recovery check,
overall score by BlocWeather rock state. Then a per-crag explorer: precipitation, the dry/damp/wet
state of every source hour by hour, and the services' own scores next to BlocWeather's modelled
rock saturation.
"""

from __future__ import annotations

import html
from collections import defaultdict
from datetime import date, datetime, timedelta

import plotly.graph_objects as go
from plotly.subplots import make_subplots

from climbcompare import compare
from climbcompare.compare import LABELS, build_index, local_date
from climbcompare.normalize import SOURCES, Reading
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
}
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


def agreement_figure(stats: list[compare.PairStats], present: list[str]) -> go.Figure:
    labels = [LABELS[s] for s in present]
    kappa = [[None] * len(present) for _ in present]
    agree = [[""] * len(present) for _ in present]
    for stat in stats:
        i, j = present.index(stat.a), present.index(stat.b)
        for a, b in ((i, j), (j, i)):
            kappa[a][b] = stat.kappa
            agree[a][b] = f"{stat.agree * 100:.0f}% same, {stat.hours} h, {stat.crags} crags"
    text = [["" if v is None else f"{v:.2f}" for v in row] for row in kappa]
    fig = go.Figure(
        go.Heatmap(
            z=kappa,
            x=labels,
            y=labels,
            text=text,
            texttemplate="%{text}",
            customdata=agree,
            colorscale="Blues",
            zmin=0,
            zmax=1,
            xgap=2,
            ygap=2,
            hoverongaps=False,
            colorbar={"title": "kappa"},
            hovertemplate="%{y} / %{x}<br>kappa %{text}<br>%{customdata}<extra></extra>",
        )
    )
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(height=420, margin={"l": 80, "t": 20, "r": 20, "b": 40})
    return fig


def recovery_figure(recovery: dict[str, tuple[int, int]], present: list[str]) -> go.Figure:
    sources = [s for s in present if recovery.get(s, (0, 0))[0]]
    values = [recovery[s][1] / recovery[s][0] * 100 for s in sources]
    fig = go.Figure(
        go.Bar(
            x=[LABELS[s] for s in sources],
            y=values,
            marker_color=[SOURCE_COLORS[s] for s in sources],
            text=[f"{v:.0f}% of {recovery[s][0]} h" for v, s in zip(values, sources)],
            hovertemplate="%{x}: %{text} called dry after rain<extra></extra>",
        )
    )
    fig.update_yaxes(title="called dry after rain (%)", range=[0, 100])
    fig.update_layout(height=360, margin={"t": 20})
    return fig


def score_state_figure(scores: dict[str, dict[str, tuple[float, int]]]) -> go.Figure:
    fig = go.Figure()
    for source, cells in scores.items():
        states = [s for s in STATE_INDEX if s in cells]
        fig.add_bar(
            name=LABELS[source],
            x=states,
            y=[cells[s][0] for s in states],
            text=[f"n={cells[s][1]}" for s in states],
            marker_color=SOURCE_COLORS[source],
            hovertemplate=f"{LABELS[source]}: %{{y:.2f}} (%{{text}})<extra></extra>",
        )
    fig.update_xaxes(title="BlocWeather rock state for the same hour")
    fig.update_yaxes(title="mean overall score (0-5)", range=[0, 5])
    fig.update_layout(barmode="group", height=380, margin={"t": 20})
    return fig


def crag_figure(
    crag: Crag,
    hours: dict[datetime, dict[str, Reading]],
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
            note = f", score {reading.score:.1f}" if reading.score is not None else ""
            if reading.binary_only:
                note += " (dry / not dry only)"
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
</style></head><body>
<h1>Rock wetness forecasts compared</h1>
<p class="note">{summary}</p>
<p><span class="swatch" style="background:{dry}"></span>dry <span class="swatch" style="background:{damp}"></span>damp
<span class="swatch" style="background:{wet}"></span>wet (CondiCaster: wet only while it rains; beta.rocks after 24 h: dry or not dry only).
Per-source rules are in <code>climbcompare/normalize.py</code>; they are our interpretation, not the services' own definition.</p>
{sections}
<h2>Crag explorer</h2>
<p class="note">Top: BlocWeather hourly precipitation. Middle: state per source. Bottom: the services' own scores (left axis)
and BlocWeather's modelled rock saturation range (right axis). Times are crag-local.</p>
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
    present = [s for s in SOURCES if any(r.source == s for r in readings)]
    hours_label = "local climbing hours 08-18" if daytime_only else "all hours"

    table = compare.dry_hours(index, by_slug, start, days, daytime_only)
    sections = [
        _section(
            "Share of hours called dry",
            f"Per crag and source, {hours_label}, {start} for {days} days. Blank = the source does not cover the crag.",
            grid_figure(crags, compare.crag_dry_share(table), present),
            "fig-grid",
            True,
            cdn,
        ),
        _section(
            "Agreement between sources",
            "Cohen's kappa on dry / not dry, using only crags and hours both sources cover "
            "(1 = identical, 0 = no better than chance). Hover for the plain agreement and the sample size.",
            agreement_figure(compare.pairwise(index, by_slug, daytime_only), present),
            "fig-agreement",
            False,
            cdn,
        ),
    ]
    recovery = compare.rain_recovery(index, by_slug, precipitation, daytime_only)
    if recovery:
        sections.append(
            _section(
                "Called dry shortly after rain",
                f"Share of hours called dry within the recovery window after at least {compare.RAIN_MM:g} mm "
                f"({compare.POROUS_RECOVERY_HOURS} h for sandstone, gritstone and conglomerate, "
                f"{compare.OTHER_RECOVERY_HOURS} h otherwise). Reference is BlocWeather's precipitation, so it is not "
                "independent for BlocWeather; lower is more cautious, not necessarily more correct.",
                recovery_figure(recovery, present),
                "fig-recovery",
                False,
                cdn,
            )
        )
    scores = compare.score_by_reference_state(index, by_slug, daytime_only=daytime_only)
    if scores:
        sections.append(
            _section(
                "Do the scores react to modelled wetness?",
                "Mean overall score of the scoring services in hours where BlocWeather says dry, damp or wet. "
                "The scores also include temperature and wind, so this is a hint, not a measure of wetness accuracy.",
                score_state_figure(scores),
                "fig-scores",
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
            crag, by_crag.get(crag.slug, {}), precipitation.get(crag.slug, {}), saturation.get(crag.slug, {}), start, days
        )
        if fig is None:
            continue
        options.append(f"<option value='{crag.slug}'>{html.escape(crag.name)} ({crag.country}, {crag.rock})</option>")
        body = fig.to_html(full_html=False, include_plotlyjs=False, div_id=f"fig-{crag.slug}", config=CONFIG)
        boxes.append(f"<div class='crag-box' id='box-{crag.slug}' style='display:none'>{body}</div>")

    summary = (
        f"{len(crags)} crags, {', '.join(LABELS[s] for s in present)}. Forecasts from the latest snapshot of each source; "
        f"charts cover {start} for {days} days."
    )
    return PAGE.format(
        summary=html.escape(summary),
        dry=STATE_COLORS["dry"],
        damp=STATE_COLORS["damp"],
        wet=STATE_COLORS["wet"],
        sections="\n".join(sections),
        options="".join(options),
        crag_boxes="\n".join(boxes),
    )
