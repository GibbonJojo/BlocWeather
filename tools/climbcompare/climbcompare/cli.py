"""Command line interface: `python -m climbcompare <command>`."""

from __future__ import annotations

import argparse
import os
import sys
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Iterator

from climbcompare import compare, normalize, registry
from climbcompare.collectors import CollectResult, beta_rocks, blocweather, climbingweather, climbit, condicaster, eight_a
from climbcompare.db import DEFAULT_DB, Database
from climbcompare.eight_a_browser import BrowserError, SeleniumFetcher
from climbcompare.http import Fetcher

SOURCES = ("blocweather", "beta_rocks", "climbingweather", "climbit", "condicaster", "eight_a")
OPT_IN_SOURCES = ("eight_a",)  # never part of a default run
API_KEY_ENV = "CONDICASTER_API_KEY"
EIGHT_A_USERNAME_ENV = "EIGHT_A_USERNAME"
EIGHT_A_PASSWORD_ENV = "EIGHT_A_PASSWORD"


def _print_result(label: str, result: CollectResult) -> None:
    print(f"{label}: {result.summary()}")
    for note in result.notes:
        print(f"  note: {note}")
    for error in result.errors:
        print(f"  error: {error}", file=sys.stderr)


def _selected(args) -> list[registry.Crag]:
    return registry.select(registry.load_registry(), args.crag, args.group)


def _api_key() -> str | None:
    return os.environ.get(API_KEY_ENV) or None


def _parse_leads(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split(",") if part.strip())


@contextmanager
def _eight_a_client() -> Iterator[tuple[Fetcher | SeleniumFetcher, dict[str, str] | None]]:
    username = os.environ.get(EIGHT_A_USERNAME_ENV)
    password = os.environ.get(EIGHT_A_PASSWORD_ENV)
    if bool(username) != bool(password):
        raise BrowserError(f"Set both {EIGHT_A_USERNAME_ENV} and {EIGHT_A_PASSWORD_ENV}")
    if username and password:
        fetcher = SeleniumFetcher.login(username, password, min_interval=2.0)
        try:
            yield fetcher, None
        finally:
            fetcher.close()
    else:
        yield Fetcher(min_interval=2.0), eight_a.auth_headers(os.environ)


def cmd_snapshot(args, db: Database) -> int:
    crags = _selected(args)
    now = datetime.now(UTC)
    failed = False
    if "blocweather" in args.source:
        result = blocweather.collect(db, Fetcher(min_interval=0.25), crags, now)
        _print_result("blocweather", result)
        failed |= bool(result.errors)
    if "beta_rocks" in args.source:
        result = beta_rocks.collect(db, Fetcher(min_interval=1.0), crags, now)
        _print_result("beta_rocks", result)
        failed |= bool(result.errors)
    if "climbingweather" in args.source:
        result = climbingweather.collect(db, Fetcher(min_interval=1.0), crags, now)
        _print_result("climbingweather", result)
        failed |= bool(result.errors)
    if "climbit" in args.source:
        result = climbit.collect(db, Fetcher(min_interval=1.0), crags, now)
        _print_result("climbit", result)
        failed |= bool(result.errors)
    if "eight_a" in args.source:
        with _eight_a_client() as (fetcher, headers):
            if headers == {}:
                print(
                    f"eight_a: note, neither {eight_a.AUTHORIZATION_ENV}/{eight_a.COOKIE_ENV} "
                    f"nor {EIGHT_A_USERNAME_ENV}/{EIGHT_A_PASSWORD_ENV} is set",
                    file=sys.stderr,
                )
            result = eight_a.collect_conditions(db, fetcher, crags, now, headers)
            _print_result("eight_a", result)
            failed |= bool(result.errors)
    if "condicaster" in args.source:
        key = _api_key()
        if not key:
            _print_result(
                "condicaster",
                CollectResult(skipped=len(crags), notes=[f"{API_KEY_ENV} is not set"]),
            )
        else:
            result = condicaster.collect(
                db,
                Fetcher(min_interval=1.0),
                crags,
                key,
                now,
                lead_days=_parse_leads(args.lead_days),
                resolution=args.resolution,
                daily_limit=args.condicaster_limit,
                force=args.force,
            )
            _print_result("condicaster", result)
            failed |= bool(result.errors)
    return 1 if failed else 0


def cmd_ascents(args, db: Database) -> int:
    crags = [c for c in _selected(args) if c.eight_a]
    if not crags:
        print("no selected crag has an eight_a path in crags.toml")
        return 0
    with _eight_a_client() as (fetcher, headers):
        if headers == {}:
            print(
                f"note: neither {eight_a.AUTHORIZATION_ENV}/{eight_a.COOKIE_ENV} "
                f"nor {EIGHT_A_USERNAME_ENV}/{EIGHT_A_PASSWORD_ENV} is set",
                file=sys.stderr,
            )
        result = eight_a.collect(
            db, fetcher, crags, datetime.now(UTC), args.since_days, args.max_pages, headers
        )
        _print_result("eight_a", result)
        return 1 if result.errors else 0


def cmd_climbit_resolve(args, db: Database) -> int:
    result = climbit.resolve(db, Fetcher(min_interval=1.0), _selected(args), datetime.now(UTC))
    _print_result("climbit-resolve", result)
    return 1 if result.errors else 0


def cmd_condicaster_usage(args, db: Database) -> int:
    key = _api_key()
    if not key:
        print(f"{API_KEY_ENV} is not set", file=sys.stderr)
        return 2
    print(condicaster.usage(Fetcher(), key))
    return 0


def cmd_observe(args, db: Database) -> int:
    registry.select(registry.load_registry(), [args.crag_slug])
    moment = datetime.fromisoformat(args.at) if args.at else datetime.now(UTC)
    if moment.tzinfo is None:
        moment = moment.astimezone()  # naive input is interpreted as local time
    db.add_observation(args.crag_slug, moment, args.state, args.observer, args.note)
    print(f"stored: {args.crag_slug} {args.state} at {moment.astimezone(UTC):%Y-%m-%d %H:%M} UTC")
    return 0


def cmd_compare(args, db: Database) -> int:
    crags = _selected(args)
    readings = normalize.load_readings(db, crags)
    if not readings:
        print("no snapshots stored yet, run `climbcompare snapshot` first", file=sys.stderr)
        return 1
    start = date.fromisoformat(args.start) if args.start else datetime.now(UTC).date()
    if args.csv:
        print(f"wrote {compare.write_csv(args.csv, readings, crags)} readings to {args.csv}")
    print(
        compare.format_report(
            readings,
            crags,
            normalize.load_precipitation(db, crags),
            db.observations(),
            start,
            args.days,
            daytime_only=not args.all_hours,
            daily=args.daily,
        )
    )
    return 0


def cmd_report(args, db: Database) -> int:
    try:
        from climbcompare import report
    except ImportError:
        print("the HTML report needs plotly: uv pip install plotly (or pip install '.[viz]')", file=sys.stderr)
        return 2
    crags = _selected(args)
    readings = normalize.load_readings(db, crags)
    if not readings:
        print("no snapshots stored yet, run `climbcompare snapshot` first", file=sys.stderr)
        return 1
    start = date.fromisoformat(args.start) if args.start else datetime.now(UTC).date()
    page = report.build_html(
        readings,
        crags,
        normalize.load_precipitation(db, crags),
        normalize.load_saturation(db, crags),
        start,
        args.days,
        daytime_only=not args.all_hours,
        cdn=args.cdn,
    )
    path = Path(args.html)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8")
    print(f"wrote {path} ({path.stat().st_size / 1e6:.1f} MB)")
    return 0


def cmd_history_report(args, db: Database) -> int:
    try:
        from climbcompare import report
    except ImportError:
        print("the HTML report needs plotly: uv pip install plotly (or pip install '.[viz]')", file=sys.stderr)
        return 2
    crags = _selected(args)
    vintages = normalize.load_history_readings(db, crags)
    if not vintages:
        print("no forecast history stored yet, run `climbcompare snapshot` first", file=sys.stderr)
        return 1
    page = report.build_history_html(vintages, crags, daytime_only=not args.all_hours, cdn=args.cdn)
    path = Path(args.html)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8")
    print(f"wrote {path} ({path.stat().st_size / 1e6:.1f} MB)")
    return 0


def cmd_status(args, db: Database) -> int:
    now = datetime.now(UTC)
    print("snapshots:")
    for row in db.snapshot_counts():
        print(f"  {row['source']:<12} {row['kind']:<18} n={row['n']:<5} {row['first']} .. {row['last']}")
    used = db.count_today("condicaster", now)
    print(f"condicaster requests today (UTC): {used}/{condicaster.DAILY_ALLOWANCE}")
    ascents = db.ascent_summary()
    if ascents:
        print("ascents:")
        for row in ascents:
            print(f"  {row['source']:<8} {row['crag']:<20} n={row['n']:<5} {row['first']} .. {row['last']}")
    missing = [c.slug for c in registry.load_registry() if condicaster.crag_id(c) is None]
    print(f"crags without CondiCaster id: {len(missing)}" + (f" ({', '.join(missing)})" if missing else ""))
    return 0


def cmd_backup(args, db: Database) -> int:
    directory = Path(args.to)
    directory.mkdir(parents=True, exist_ok=True)
    name = f"climbcompare-{datetime.now(UTC):%Y%m%d-%H%M%S}.sqlite"
    partial = directory / (name + ".partial")
    db.backup(partial)
    partial.rename(directory / name)
    old = sorted(directory.glob("climbcompare-*.sqlite"))[: -args.keep]
    for path in old:
        path.unlink()
    print(f"wrote {directory / name}, removed {len(old)} old backup(s)")
    return 0


def _add_crag_filters(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--crag", nargs="+", metavar="SLUG", help="only these crags")
    parser.add_argument("--group", nargs="+", choices=registry.GROUPS, help="only these groups")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="climbcompare", description=__doc__)
    parser.add_argument("--db", default=str(DEFAULT_DB), help="SQLite file (default: %(default)s)")
    sub = parser.add_subparsers(dest="command", required=True)

    snap = sub.add_parser("snapshot", help="collect and store forecasts from the services")
    snap.add_argument(
        "--source",
        nargs="+",
        choices=SOURCES,
        default=[s for s in SOURCES if s not in OPT_IN_SOURCES],
        help="default: all except " + ", ".join(OPT_IN_SOURCES) + " (needs permission, name it explicitly)",
    )
    _add_crag_filters(snap)
    snap.add_argument("--lead-days", default="0,1", help="CondiCaster: crag-local day offsets (-4..7), default 0,1")
    snap.add_argument("--resolution", choices=("daily", "hourly"), default="hourly", help="CondiCaster resolution (one request either way)")
    snap.add_argument("--condicaster-limit", type=int, default=condicaster.DAILY_ALLOWANCE)
    snap.add_argument("--force", action="store_true", help="CondiCaster: repeat requests already stored today")
    snap.set_defaults(func=cmd_snapshot)

    clr = sub.add_parser("climbit-resolve", help="look up Climbit area ids for the US crags")
    _add_crag_filters(clr)
    clr.set_defaults(func=cmd_climbit_resolve)

    use = sub.add_parser("condicaster-usage", help="show CondiCaster allowance (free request)")
    use.set_defaults(func=cmd_condicaster_usage)

    obs = sub.add_parser("observe", help="record an on-site observation (ground truth)")
    obs.add_argument("crag_slug")
    obs.add_argument("state", choices=("dry", "damp", "wet"))
    obs.add_argument("--at", help="ISO timestamp, default now; naive values are local time")
    obs.add_argument("--observer")
    obs.add_argument("--note")
    obs.set_defaults(func=cmd_observe)

    cmp = sub.add_parser("compare", help="compare the sources on the latest snapshots")
    _add_crag_filters(cmp)
    cmp.add_argument("--days", type=int, default=3, help="number of days to compare (default 3)")
    cmp.add_argument("--start", help="first local date, YYYY-MM-DD (default today UTC)")
    cmp.add_argument("--all-hours", action="store_true", help="include nights (default: local 08-18 only)")
    cmp.add_argument("--daily", action="store_true", help="also list dry hours per crag and day")
    cmp.add_argument("--csv", help="also write the normalised hourly readings to this CSV file")
    cmp.set_defaults(func=cmd_compare)

    rep = sub.add_parser("report", help="write an interactive HTML report (needs plotly)")
    _add_crag_filters(rep)
    rep.add_argument("--html", default=str(DEFAULT_DB.parent / "report.html"), help="output file (default: %(default)s)")
    rep.add_argument("--days", type=int, default=3)
    rep.add_argument("--start", help="first local date, YYYY-MM-DD (default today UTC)")
    rep.add_argument("--all-hours", action="store_true", help="statistics over all hours (default: local 08-18)")
    rep.add_argument("--cdn", action="store_true", help="load plotly.js from a CDN instead of embedding it (smaller file)")
    rep.set_defaults(func=cmd_report)

    hist_rep = sub.add_parser("history-report", help="write the full forecast-history HTML report (needs plotly)")
    _add_crag_filters(hist_rep)
    hist_rep.add_argument(
        "--html",
        default=str(DEFAULT_DB.parent / "history-report.html"),
        help="output file (default: %(default)s)",
    )
    hist_rep.add_argument("--all-hours", action="store_true", help="include nights (default: local 08-18 only)")
    hist_rep.add_argument("--cdn", action="store_true", help="load plotly.js from a CDN instead of embedding it")
    hist_rep.set_defaults(func=cmd_history_report)

    status = sub.add_parser("status", help="show what has been collected")
    status.set_defaults(func=cmd_status)

    asc = sub.add_parser("ascents", help="fetch recent logged ascents from 8a.nu (needs permission and credentials)")
    _add_crag_filters(asc)
    asc.add_argument("--since-days", type=int, default=14, help="how far back to fetch (default 14)")
    asc.add_argument("--max-pages", type=int, default=50, help="safety limit per crag, 20 ascents per page (default 50)")
    asc.set_defaults(func=cmd_ascents)

    backup = sub.add_parser("backup", help="copy the database into a directory and prune old copies")
    backup.add_argument("--to", default=str(DEFAULT_DB.parent / "backups"), help="target directory (default: %(default)s)")
    backup.add_argument("--keep", type=int, default=14, help="number of backups to keep (default 14)")
    backup.set_defaults(func=cmd_backup)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    db = Database(args.db)
    try:
        return args.func(args, db)
    except condicaster.AuthError as exc:
        print(f"CondiCaster rejected the API key: {exc}", file=sys.stderr)
        return 2
    except eight_a.AuthError as exc:
        print(f"8a.nu refused the request ({exc}); check {eight_a.AUTHORIZATION_ENV} / {eight_a.COOKIE_ENV}", file=sys.stderr)
        return 2
    except BrowserError as exc:
        print(f"8a.nu browser session failed: {exc}", file=sys.stderr)
        return 2
    finally:
        db.close()
