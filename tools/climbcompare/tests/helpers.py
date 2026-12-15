from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from climbcompare.http import HttpError, Response


@dataclass
class FakeFetcher:
    """Maps a URL (without query string) to data, an HttpError, or a callable(params) -> data."""

    routes: dict = field(default_factory=dict)
    calls: list = field(default_factory=list)

    def get(self, url, params=None, headers=None):
        self.calls.append((url, params, headers))
        route = self.routes[url]
        if callable(route):
            route = route(params)
        if isinstance(route, HttpError):
            raise route
        return Response(route)

    def post_json(self, url, payload, headers=None):
        return self.get(url, payload, headers)


NOW = datetime(2026, 12, 14, 11, 30, tzinfo=UTC)
