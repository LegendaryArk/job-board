"""Hacker News 'Who is hiring' comments that mention internships."""
from __future__ import annotations

import html
import re

from ..http import Fetcher
from ..models import FetchResult, RawJob

API = "https://hn.algolia.com/api/v1"
_WANT = re.compile(r"\bintern(s|ships?)?\b|\bco-?ops?\b", re.I)
_NEG = re.compile(r"\bno (interns?|internships?|juniors?)\b|\bnot (hiring|offering|taking|accepting) (any )?intern", re.I)


def parse_comments(story_id: int, hits: list[dict]) -> list[RawJob]:
    out = []
    for h in hits:
        body = h.get("comment_text") or ""
        if h.get("parent_id") != story_id or not _WANT.search(body) or _NEG.search(body):
            continue
        head = html.unescape(re.sub(r"<[^>]+>", " ", re.split(r"<p>|\n", body)[0]))
        parts = [p.strip() for p in head.split("|") if p.strip()]
        if len(parts) < 2 or len(parts[0]) > 60:
            continue
        title = next((p for p in parts[1:] if _WANT.search(p) and len(p) < 120), "Internship mentioned in post")
        loc = [p for p in parts[1:] if re.search(r"remote|on-?site|hybrid|, [A-Z]{2}\b", p, re.I) and len(p) < 80][:1]
        company = re.sub(r"\s*\(.*?\)|\s*https?://\S+", "", parts[0]).strip()
        out.append(RawJob(ref=str(h["objectID"]), company=company or parts[0], title=title, url=f"https://news.ycombinator.com/item?id={h['objectID']}",
                          locations=loc, posted_at=h.get("created_at_i"), description=body))
    return out


async def fetch(f: Fetcher) -> FetchResult:
    r = await f.get(f"{API}/search_by_date", params={"tags": "story,author_whoishiring", "query": "who is hiring", "hitsPerPage": 5})
    r.raise_for_status()
    stories = [int(h["objectID"]) for h in r.json()["hits"] if "who is hiring" in h["title"].lower()][:2]
    jobs = []
    for sid in stories:
        for q in ("intern", "internship", "co-op"):
            r = await f.get(f"{API}/search", params={"tags": f"comment,story_{sid}", "query": q, "hitsPerPage": 100})
            r.raise_for_status()
            jobs += parse_comments(sid, r.json()["hits"])
    return FetchResult("hn", list({j.ref: j for j in jobs}.values()))
