#!/usr/bin/env python3
"""Merge a BlocWeather locations JSON export into a migrated PostgreSQL database."""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any


def fail(message: str) -> ValueError:
    return ValueError(message)


def rows(bundle: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = bundle.get(key)
    if not isinstance(value, list) or not all(isinstance(row, dict) for row in value):
        raise fail(f"'{key}' must be an array of objects")
    return value


def text(row: dict[str, Any], key: str, where: str) -> str:
    value = row.get(key)
    if not isinstance(value, str) or not value:
        raise fail(f"{where}.{key} must be a non-empty string")
    return value


def sql_text(value: str | None) -> str:
    if value is None:
        return "NULL"
    return "'" + value.replace("'", "''") + "'"


def sql_uuid(value: Any, where: str) -> str:
    try:
        return sql_text(str(uuid.UUID(str(value))))
    except (ValueError, AttributeError, TypeError) as exc:
        raise fail(f"{where} must be a UUID") from exc


def sql_timestamp(value: Any, where: str) -> str:
    if not isinstance(value, str):
        raise fail(f"{where} must be an ISO timestamp")
    try:
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise fail(f"{where} must be an ISO timestamp") from exc
    return sql_text(value)


def sql_number(value: Any, where: str, *, integer: bool = False) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise fail(f"{where} must be a number")
    if not math.isfinite(value):
        raise fail(f"{where} must be finite")
    if integer and not isinstance(value, int):
        raise fail(f"{where} must be an integer")
    return str(value) if integer else format(value, ".17g")


def sql_optional_number(value: Any, where: str, *, integer: bool = False) -> str:
    return "NULL" if value is None else sql_number(value, where, integer=integer)


def sql_array(value: Any, where: str) -> str:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise fail(f"{where} must be an array of strings")
    return "ARRAY[" + ", ".join(sql_text(item) for item in value) + "]::TEXT[]"


def build_sql(bundle: dict[str, Any]) -> tuple[str, tuple[int, int, int]]:
    if bundle.get("format") != "blocweather-location-data" or bundle.get("version") != 1:
        raise fail("Unsupported location export format or version")

    countries = rows(bundle, "countries")
    regions = rows(bundle, "regions")
    crags = rows(bundle, "crags")
    country_ids = {str(uuid.UUID(text(row, "id", "countries[]"))) for row in countries}
    region_ids = {str(uuid.UUID(text(row, "id", "regions[]"))) for row in regions}
    statements = ["BEGIN;"]

    for index, row in enumerate(countries):
        where = f"countries[{index}]"
        code = text(row, "code", where)
        if len(code) != 2:
            raise fail(f"{where}.code must be a two-character country code")
        statements.append(
            "INSERT INTO countries (id, name, code, slug, created_at) VALUES "
            f"({sql_uuid(row.get('id'), where + '.id')}, "
            f"{sql_text(text(row, 'name', where))}, "
            f"{sql_text(code)}, "
            f"{sql_text(text(row, 'slug', where))}, "
            f"{sql_timestamp(row.get('created_at'), where + '.created_at')}) "
            "ON CONFLICT (id) DO UPDATE SET "
            "name = EXCLUDED.name, code = EXCLUDED.code, slug = EXCLUDED.slug, "
            "created_at = EXCLUDED.created_at;"
        )

    for index, row in enumerate(regions):
        where = f"regions[{index}]"
        country_id = str(uuid.UUID(str(row.get("country_id"))))
        if country_id not in country_ids:
            raise fail(f"{where}.country_id does not exist in this export")
        statements.append(
            "INSERT INTO subregions (id, name, country_id, slug, created_at) VALUES "
            f"({sql_uuid(row.get('id'), where + '.id')}, "
            f"{sql_text(text(row, 'name', where))}, "
            f"{sql_uuid(row.get('country_id'), where + '.country_id')}, "
            f"{sql_text(text(row, 'slug', where))}, "
            f"{sql_timestamp(row.get('created_at'), where + '.created_at')}) "
            "ON CONFLICT (id) DO UPDATE SET "
            "name = EXCLUDED.name, country_id = EXCLUDED.country_id, "
            "slug = EXCLUDED.slug, created_at = EXCLUDED.created_at;"
        )

    for index, row in enumerate(crags):
        where = f"crags[{index}]"
        country_id = str(uuid.UUID(str(row.get("country_id"))))
        if country_id not in country_ids:
            raise fail(f"{where}.country_id does not exist in this export")
        subregion_id = row.get("subregion_id")
        if subregion_id is not None and str(uuid.UUID(str(subregion_id))) not in region_ids:
            raise fail(f"{where}.subregion_id does not exist in this export")
        latitude = sql_number(row.get("latitude"), where + ".latitude")
        longitude = sql_number(row.get("longitude"), where + ".longitude")
        if not -90 <= float(latitude) <= 90 or not -180 <= float(longitude) <= 180:
            raise fail(f"{where} has coordinates outside valid latitude/longitude ranges")
        rock_type = row.get("rock_type")
        exposure = row.get("exposure")
        description = row.get("description")
        if rock_type is not None and not isinstance(rock_type, str):
            raise fail(f"{where}.rock_type must be a string or null")
        if exposure is not None and not isinstance(exposure, str):
            raise fail(f"{where}.exposure must be a string or null")
        if description is not None and not isinstance(description, str):
            raise fail(f"{where}.description must be a string or null")
        statements.append(
            "INSERT INTO spots (id, name, slug, location, latitude, longitude, country_id, "
            "subregion_id, description, elevation_meters, rock_type, exposure, climbing_types, "
            "created_at, updated_at) VALUES ("
            f"{sql_uuid(row.get('id'), where + '.id')}, "
            f"{sql_text(text(row, 'name', where))}, "
            f"{sql_text(text(row, 'slug', where))}, "
            f"ST_SetSRID(ST_MakePoint({longitude}, {latitude}), 4326)::geography, "
            f"{latitude}, {longitude}, "
            f"{sql_uuid(row.get('country_id'), where + '.country_id')}, "
            f"{sql_uuid(subregion_id, where + '.subregion_id') if subregion_id is not None else 'NULL'}, "
            f"{sql_text(description)}, "
            f"{sql_optional_number(row.get('elevation_meters'), where + '.elevation_meters', integer=True)}, "
            f"{sql_text(rock_type)}::rock_type, {sql_text(exposure)}::exposure_type, "
            f"{sql_array(row.get('climbing_types'), where + '.climbing_types')}, "
            f"{sql_timestamp(row.get('created_at'), where + '.created_at')}, "
            f"{sql_timestamp(row.get('updated_at'), where + '.updated_at')}) "
            "ON CONFLICT (id) DO UPDATE SET "
            "name = EXCLUDED.name, slug = EXCLUDED.slug, location = EXCLUDED.location, "
            "latitude = EXCLUDED.latitude, longitude = EXCLUDED.longitude, "
            "country_id = EXCLUDED.country_id, subregion_id = EXCLUDED.subregion_id, "
            "description = EXCLUDED.description, elevation_meters = EXCLUDED.elevation_meters, "
            "rock_type = EXCLUDED.rock_type, exposure = EXCLUDED.exposure, "
            "climbing_types = EXCLUDED.climbing_types, created_at = EXCLUDED.created_at, "
            "updated_at = EXCLUDED.updated_at;"
        )

    statements.append("COMMIT;")
    return "\n".join(statements) + "\n", (len(countries), len(regions), len(crags))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path, help="JSON file downloaded from Admin > Spots")
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL"),
        help="destination PostgreSQL URL (defaults to DATABASE_URL)",
    )
    parser.add_argument("--dry-run", action="store_true", help="validate and report counts without importing")
    args = parser.parse_args()

    try:
        bundle = json.loads(args.export.read_text(encoding="utf-8"))
        if not isinstance(bundle, dict):
            raise fail("Export root must be a JSON object")
        sql, counts = build_sql(bundle)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"Import validation failed: {exc}", file=sys.stderr)
        return 2

    print(f"Validated {counts[0]} countries, {counts[1]} regions, and {counts[2]} crags.")
    if args.dry_run:
        print("Dry run: destination database was not changed.")
        return 0
    if not args.database_url:
        print("Set DATABASE_URL or pass --database-url.", file=sys.stderr)
        return 2
    psql = shutil.which("psql")
    if not psql:
        print("psql was not found; install the PostgreSQL client tools.", file=sys.stderr)
        return 2

    result = subprocess.run(
        [psql, "--no-psqlrc", "--set", "ON_ERROR_STOP=1", "--dbname", args.database_url],
        input=sql,
        text=True,
        check=False,
    )
    if result.returncode:
        print(
            f"Import failed (psql exited {result.returncode}); its transaction was rolled back.",
            file=sys.stderr,
        )
        return result.returncode
    print("Location data imported successfully. Existing destination-only records were kept.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
