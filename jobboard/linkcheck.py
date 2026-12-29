"""Open postings that only community lists know about, and close the ones whose page is gone."""
from __future__ import annotations

import asyncio
from collections import defaultdict
from urllib.parse import urlparse

from . import db, pipeline
from .http import Fetcher, is_public_url

RECHECK = 5 * 86400
# These answer 200 for closed postings, or refuse plain requests, so checking them proves nothing.
SKIP = ("myworkdayjobs.com", "myworkdaysite.com", "linkedin.com", "tesla.com", "indeed.com", "joinhandshake.com", "icims.com")


def due(c, limit: int) -> list:
    skip = " ".join(f"AND url NOT LIKE '%{h}/%'" for h in SKIP)
    return c.execute(f"""SELECT id,url,link_dead FROM jobs WHERE active=1 AND term_past=0 {skip}
      AND NOT EXISTS(SELECT 1 FROM job_sources s WHERE s.job_id=jobs.id AND (s.direct=1 OR s.source='clip'))
      AND (link_checked IS NULL OR link_checked<? OR link_dead=1 AND link_checked<?) ORDER BY link_dead=1 DESC, link_checked LIMIT ?""",
                     (db.now() - RECHECK, db.now() - 20 * 3600, limit)).fetchall()


async def run(f: Fetcher, limit: int) -> int:
    with db.connect() as c:
        rows = [r for r in due(c, limit) if is_public_url(r["url"])]
    pipeline.progress.set(step="Checking older links", done=0, total=len(rows))
    seen: dict[int, bool | None] = {}

    async def one(r):
        try:
            res = await asyncio.wait_for(f.get(r["url"]), 60)
            seen[r["id"]] = res.status_code in (404, 410)
        except (Exception, asyncio.TimeoutError):
            seen[r["id"]] = None              # no answer proves nothing
        pipeline.progress.set(done=len(seen))
    await asyncio.gather(*(one(r) for r in rows))
    by_host = defaultdict(list)
    for r in rows:
        if seen[r["id"]] is not None:
            by_host[urlparse(r["url"]).netloc].append(seen[r["id"]])
    # A site that says "not found" to nearly everything is turning us away, not closing jobs.
    unreliable = {h for h, v in by_host.items() if len(v) >= 5 and sum(v) / len(v) > 0.6}
    with db.connect() as c:
        s = pipeline.Store(c)
        for r in rows:
            gone = seen[r["id"]] if urlparse(r["url"]).netloc not in unreliable else None
            # Gone on two separate days, so an outage cannot close a posting.
            c.execute("UPDATE jobs SET link_checked=?, link_dead=? WHERE id=?", (db.now(), r["link_dead"] if gone is None else r["link_dead"] + 1 if gone else 0, r["id"]))
        s.settle([r["id"] for r in rows])
        pipeline.progress.add(s)
    return s.closed
