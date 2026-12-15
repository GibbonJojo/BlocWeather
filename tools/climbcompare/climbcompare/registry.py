"""Crag registry loaded from crags.toml."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_REGISTRY = Path(__file__).resolve().parent.parent / "crags.toml"
GROUPS = ("europe", "nrw_rlp", "us")


@dataclass(frozen=True)
class Crag:
    slug: str
    name: str
    group: str
    country: str
    rock: str
    lat: float
    lon: float
    tz: str
    blocweather: str | None = None
    beta_rocks: str | None = None
    condicaster: int | None = None
    highset: str | None = None
    climbingweather: int | None = None
    climbit: str | None = None
    eight_a: str | None = None
    eight_a_ascents: str | None = None


def load_registry(path: Path = DEFAULT_REGISTRY) -> list[Crag]:
    with open(path, "rb") as fh:
        raw = tomllib.load(fh)
    crags = [Crag(slug=slug, **fields) for slug, fields in raw["crags"].items()]
    for crag in crags:
        if crag.group not in GROUPS:
            raise ValueError(f"{crag.slug}: unknown group {crag.group!r}")
    return crags


def select(
    crags: list[Crag],
    slugs: list[str] | None = None,
    groups: list[str] | None = None,
) -> list[Crag]:
    known = {c.slug for c in crags}
    unknown = set(slugs or []) - known
    if unknown:
        raise ValueError(f"unknown crag(s): {', '.join(sorted(unknown))}")
    return [
        c
        for c in crags
        if (not slugs or c.slug in slugs) and (not groups or c.group in groups)
    ]
