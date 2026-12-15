"""Minimal polite JSON-over-HTTP client (stdlib only)."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any

USER_AGENT = "climbcompare/0.1 (private research project)"


class HttpError(Exception):
    def __init__(self, status: int, body: str, headers: dict[str, str]):
        super().__init__(f"HTTP {status}: {body[:200]}")
        self.status = status
        self.body = body
        self.headers = headers


@dataclass
class Response:
    data: Any
    headers: dict[str, str] = field(default_factory=dict)
    status: int = 200


class Fetcher:
    """GET JSON with a minimum interval between requests to the same host."""

    def __init__(self, min_interval: float = 1.0, timeout: float = 30.0):
        self.min_interval = min_interval
        self.timeout = timeout
        self._last_request: dict[str, float] = {}

    def get(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Response:
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        return self._send(url, None, headers)

    def post_json(self, url: str, payload: Any, headers: dict[str, str] | None = None) -> Response:
        body = json.dumps(payload).encode()
        return self._send(url, body, {"Content-Type": "application/json", **(headers or {})})

    def _send(self, url: str, body: bytes | None, headers: dict[str, str] | None) -> Response:
        host = urllib.parse.urlparse(url).netloc
        wait = self.min_interval - (time.monotonic() - self._last_request.get(host, float("-inf")))
        if wait > 0:
            time.sleep(wait)
        request = urllib.request.Request(
            url,
            data=body,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                body = resp.read()
                return Response(json.loads(body), dict(resp.headers), resp.status)
        except urllib.error.HTTPError as exc:
            raise HttpError(exc.code, exc.read().decode(errors="replace"), dict(exc.headers)) from exc
        finally:
            self._last_request[host] = time.monotonic()
