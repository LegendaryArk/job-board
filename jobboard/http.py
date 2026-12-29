"""Polite async HTTP: a few connections per host, spacing, and Retry-After."""
from __future__ import annotations

import asyncio
import ipaddress
from collections import defaultdict
from urllib.parse import urlparse

import httpx

from .config import USER_AGENT


class Blocked(Exception):
    """The site refused the request. We stop asking for this run."""


class Fetcher:
    def __init__(self, per_host: int = 6, spacing: float = 0.05):
        self.client = httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=httpx.Timeout(25, connect=8),
            limits=httpx.Limits(max_connections=60))
        self._sem = defaultdict(lambda: asyncio.Semaphore(per_host))
        self._spacing = spacing
        self._refused: dict[str, str] = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.client.aclose()

    async def get(self, url: str, **kw) -> httpx.Response:
        host = urlparse(url).netloc
        async with self._sem[host]:
            for attempt in range(3):
                if host in self._refused:
                    raise Blocked(self._refused[host])
                await asyncio.sleep(self._spacing)
                try:
                    r = await self.client.get(url, **kw)
                except (httpx.TimeoutException, httpx.TransportError):
                    if attempt == 1:
                        raise
                    continue
                if r.status_code in (429, 503):
                    wait = r.headers.get("retry-after", "")
                    delay = float(wait) if wait.isdigit() else 5 * (attempt + 1)
                    if attempt == 2 or delay > 30:
                        self._refused[host] = f"{host} is rate limiting us (HTTP {r.status_code})"
                        raise Blocked(self._refused[host])
                    await asyncio.sleep(delay)
                    continue
                if r.status_code in (401, 403):
                    raise Blocked(f"{host} refused the request (HTTP {r.status_code})")
                return r
        raise Blocked(f"{host} did not respond")


def is_public_url(url: str) -> bool:
    """Only follow ordinary web links found in feeds, never local addresses."""
    u = urlparse(url)
    host = u.hostname or ""
    if u.scheme not in ("http", "https") or "." not in host or host.endswith((".local", ".internal", ".localhost")):
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return True
