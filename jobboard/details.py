"""Fetch one posting's description, using the board's API or the page's JobPosting data."""
from __future__ import annotations

import html
import json
import re

from .http import Fetcher, is_public_url
from .normalize import canonical_url
from .sources.boards import board_from_url


def find_jobposting(page: str) -> dict | None:
    """Most career sites embed schema.org JobPosting data for search engines."""
    for m in re.finditer(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            data = json.loads(m[1].strip(), strict=False)
        except ValueError:
            continue
        stack = [data]
        while stack:
            x = stack.pop()
            if isinstance(x, list):
                stack += x
            elif isinstance(x, dict):
                if x.get("@type") in ("JobPosting", ["JobPosting"]):
                    return x
                stack += [v for v in x.values() if isinstance(v, (list, dict))]
    return None


async def fetch_detail(f: Fetcher, source: str, ref: str, url: str) -> dict | None:
    """-> {description, deadline?} or None when the page has nothing readable."""
    kind, _, slug = source.partition(":")
    canon = canonical_url(url)
    if not slug and (b := board_from_url(url)):
        kind, slug = b
        ref = canon.split(":", 1)[1] if canon.startswith(kind + ":") else ""
    if kind == "greenhouse" and slug and ref:
        r = await f.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{ref}")
        if r.status_code == 200:
            return {"description": html.unescape(r.json().get("content") or "")}
    if kind == "lever" and slug and ref:
        r = await f.get(f"https://api.lever.co/v0/postings/{slug}/{ref}")
        if r.status_code == 200:
            j = r.json()
            return {"description": (j.get("description") or "") + "".join(f"<h3>{x['text']}</h3><ul>{x['content']}</ul>" for x in j.get("lists") or [])}
    if kind == "smartrecruiters" and slug and ref:
        r = await f.get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{ref}")
        if r.status_code == 200:
            sec = ((r.json().get("jobAd") or {}).get("sections") or {})
            return {"description": "".join(f"<h3>{s.get('title') or ''}</h3>{s['text']}" for s in sec.values() if isinstance(s, dict) and s.get("text"))}
    if not is_public_url(url):
        return None
    r = await f.get(url)
    if r.status_code >= 400:
        return None
    if p := find_jobposting(r.text[:3_000_000]):
        d = p.get("description") or ""
        d = html.unescape(d) if "&lt;" in d else d
        return {"description": d, "deadline": str(p.get("validThrough") or "")[:10] or None} if d else None
    return None
