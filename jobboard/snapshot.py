"""The shared snapshot: what the daily GitHub run found, minus descriptions and anything personal."""
from __future__ import annotations

import gzip
import json
import logging
from pathlib import Path

from . import config, db
from .http import Fetcher
from .models import RawJob
from .normalize import canonical_url, company_key
from .sources import registry

log = logging.getLogger("jobboard")
VERSION = 1
KEEP_CLOSED = 30 * 86400
_LOCAL = ("clip", "browser")          # collected on one person's computer, so never shared
_CO = ("key", "name", "size", "website", "about", "funded_at", "funding", "funding_url", "probed_at")
_BOARD = ("kind", "slug", "company", "origin", "polled_at", "fails", "error", "found")


def build() -> dict:
    from .pipeline import decode
    with db.connect() as c:
        srcs: dict[int, list] = {}
        for r in c.execute("SELECT job_id,source,ref,url,direct,active,misses FROM job_sources ORDER BY direct DESC, source, ref"):
            if r["source"].split(":")[0] not in _LOCAL:
                srcs.setdefault(r["job_id"], []).append(list(r)[1:])
        jobs = []
        for row in c.execute("SELECT * FROM jobs WHERE active=1 OR closed_at>? ORDER BY id", (db.now() - KEEP_CLOSED,)):
            if row["id"] not in srcs:
                continue
            j = decode(row)
            given = {k: v for k, v in j["given"].items() if v}
            if j["description"]:
                given["hints"] = {k: j[k] for k in ("skills", "levels", "auth", "terms", "categories")}
            keep = ("company", "title", "url", "locations", "salary", "deadline", "category_hint", "posted_at", "first_seen", "active", "closed_at", "link_checked", "link_dead")
            jobs.append({k: j[k] for k in keep if j[k]} | {"given": given, "sources": srcs[row["id"]]})
        return {
            "version": VERSION, "built_at": db.get_kv(c, "last_refresh", 0), "history": db.get_kv(c, "history", []), "jobs": jobs,
            "boards": [{k: r[k] for k in _BOARD} for r in c.execute("SELECT * FROM boards ORDER BY kind,slug")],
            "companies": [{k: r[k] for k in _CO if r[k]} for r in c.execute("SELECT * FROM companies WHERE funded_at IS NOT NULL OR probed_at IS NOT NULL ORDER BY key")],
            "sources": [dict(r) for r in c.execute("SELECT * FROM source_status ORDER BY name")],
        }


def pack(data: dict) -> bytes:
    return gzip.compress(json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode(), 9, mtime=0)


def unpack(raw: bytes) -> dict:
    data = json.loads(gzip.decompress(raw))
    if data.get("version") != VERSION:
        raise ValueError("the shared update needs a newer version of the app; run git pull")
    return data


def apply(data: dict):
    """Merge a snapshot in. On an empty database this restores it exactly."""
    from .pipeline import Store, _breathe
    with db.connect() as c:
        s = Store(c)
        fresh = not c.execute("SELECT 1 FROM jobs LIMIT 1").fetchone()
        # Something checked here since the snapshot was built is better evidence than the snapshot.
        newer = fresh or data["built_at"] > db.get_kv(c, "last_refresh", 0)
        touched = set()
        for n, j in enumerate(data["jobs"]):
            _breathe(c, n)
            g, src, open_ = j["given"], j["sources"], bool(j.get("active"))
            r = RawJob(ref=src[0][1], company=j["company"], title=j["title"], url=j["url"], locations=j.get("locations", []), posted_at=j.get("posted_at"), deadline=j.get("deadline"),
                       terms=g.get("terms", []), degrees=g.get("degrees", []), sponsorship=g.get("sponsorship", ""), remote=g.get("remote", False), hints=g.get("hints", {}),
                       category_hint=j.get("category_hint", ""), salary=j.get("salary", ""))
            job_id = None
            for source, ref, url, *_ in [] if fresh else src:
                job_id, _known = s._find(source, r_at(r, ref), canonical_url(url), company_key(r.company), fuzzy=False)
                if job_id: break
            if job_id is None and not fresh:
                job_id, _known = s._find(src[0][0], r, canonical_url(src[0][2]), company_key(r.company))
            if job_id is None:
                if not open_ and not fresh:
                    continue
                keep = {k: j.get(k) for k in ("closed_at", "link_checked")} | {"active": int(open_), "link_dead": j.get("link_dead", 0)}
                job_id = s.insert(r, **keep, **({"first_seen": j["first_seen"]} if fresh else {}))
            elif newer:
                s.merge(job_id, r, any(x[3] for x in src))
                c.execute("UPDATE jobs SET link_checked=?, link_dead=? WHERE id=?", (j.get("link_checked"), j.get("link_dead", 0), job_id))
            update = "UPDATE SET direct=excluded.direct, active=excluded.active, misses=excluded.misses" if newer else "NOTHING"
            for source, ref, url, direct, active, misses in src:
                c.execute(f"INSERT INTO job_sources(source,ref,job_id,canon,url,direct,active,misses) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(source,ref) DO {update}",
                          (source, ref, job_id, canonical_url(url), url, direct, active, misses))
                touched.add(c.execute("SELECT job_id FROM job_sources WHERE source=? AND ref=?", (source, ref)).fetchone()[0])
        s.settle(touched)
        for b in data["boards"]:
            c.execute("INSERT OR IGNORE INTO boards(kind,slug,company,origin) VALUES(?,?,?,?)", (b["kind"], b["slug"], b["company"], b["origin"]))
            if newer:       # polled in the snapshot run, so there is no need to poll again here yet
                c.execute("UPDATE boards SET polled_at=?, fails=?, error=?, found=?, etag='' WHERE kind=? AND slug=? AND coalesce(polled_at,0)<?",
                          (b["polled_at"], b["fails"], b["error"], b["found"], b["kind"], b["slug"], b["polled_at"] or 0))
        for co in data["companies"]:
            co = dict.fromkeys(_CO, "") | {"funded_at": None, "probed_at": None} | co
            c.execute("INSERT OR IGNORE INTO companies(key,name,size,website,about) VALUES(?,?,?,?,?)", (co["key"], co["name"], co["size"], co["website"], co["about"]))
            c.execute("UPDATE companies SET probed_at=max(coalesce(probed_at,0),?) WHERE key=?", (co["probed_at"] or 0, co["key"]))
            if co["funded_at"]:
                c.execute("UPDATE companies SET funded_at=?, funding=?, funding_url=?, about=CASE WHEN about='' THEN ? ELSE about END WHERE key=? AND coalesce(funded_at,0)<?",
                          (co["funded_at"], co["funding"], co["funding_url"], co["about"], co["key"], co["funded_at"]))
        if fresh:
            db.set_kv(c, "history", data["history"])
            for r in data["sources"]:
                c.execute("INSERT OR IGNORE INTO source_status VALUES(?,?,?,?,?)", (r["name"], r["ran_at"], r["ok"], r["count"], r["message"]))
        db.set_kv(c, "snapshot", {"built_at": data["built_at"], "history": data["history"][-14:]})
    return s


def r_at(r: RawJob, ref: str) -> RawJob:
    r.ref = ref
    return r


async def sync(f: Fetcher) -> None:
    """Pull the latest snapshot if there is a new one. The refresh continues without it."""
    from .pipeline import _status, explain, progress
    url = config.SNAPSHOT or registry.load().get("snapshot") or "off"
    if url == "off":
        return
    try:
        with db.connect() as c:
            etag = db.get_kv(c, "snapshot_etag", {})
        r = await f.get(url, headers={"If-None-Match": etag["etag"]} if etag.get("url") == url and etag.get("etag") else {})
        if r.status_code == 304:
            return
        r.raise_for_status()
        data = unpack(r.content)
        s = apply(data)
        progress.add(s)
        with db.connect() as c:
            db.set_kv(c, "snapshot_etag", {"url": url, "etag": r.headers.get("etag", "")})
            _status(c, "shared", True, sum(bool(j.get("active")) for j in data["jobs"]), "")
    except Exception as e:
        log.info("shared update: %s", explain(e))
        with db.connect() as c:
            _status(c, "shared", False, 0, explain(e))


def summary(data: dict) -> str:
    h = data["history"][-1] if data["history"] else {"open": 0, "new": 0, "closed": 0, "reopened": 0, "at": 0}
    import datetime as dt
    when = dt.datetime.fromtimestamp(h["at"], dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    out = [f"## Internship data, {when}", "", f"**{h['open']:,} open postings.** {h['new']:,} new, {h['closed']:,} closed, {h['reopened']:,} reopened in this run.", "",
           "| Source | Status | Found | Notes |", "|---|---|---:|---|"]
    out += [f"| {r['name']} | {'ok' if r['ok'] else '**failed**'} | {r['count'] or 0:,} | {r['message'].replace('|', '/')} |" for r in data["sources"]]
    return "\n".join(out) + "\n"


def write(folder: Path, min_share: float = 0.0) -> str:
    """Save the snapshot. Refuses if postings collapsed since the last run, which means something broke."""
    data = build()
    h = data["history"]
    if len(h) > 1 and h[-1]["open"] < h[-2]["open"] * min_share:
        raise SystemExit(f"Open postings fell from {h[-2]['open']} to {h[-1]['open']}. Not publishing; check the source results above.")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "jobs.json.gz").write_bytes(pack(data))
    text = summary(data)
    (folder / "README.md").write_text(text + "\nWritten by the daily refresh workflow. The app reads `jobs.json.gz`. Descriptions are left out; each posting links to the original.\n")
    return text
