"""fetch -> normalize -> dedupe -> classify -> score -> store"""
from __future__ import annotations

import asyncio
import json
from collections import Counter
import logging
import re
import threading
import time

import nh3
import yaml

from . import classify, config, db, scoring, startups
from .http import Blocked, Fetcher
from .models import FetchResult, RawJob
from .normalize import canonical_url, city_set, company_key, parse_location, title_key
from .skills import find_skills
from .sources import boards, feeds, hn, registry

log = logging.getLogger("jobboard")
RULES = 3            # raise when classification rules change
BOARD_INTERVAL = 10 * 3600
MAX_BOARDS = {"greenhouse": 450}       # per run; it starts refusing requests at around 500
_TAGS = {"p", "br", "ul", "ol", "li", "b", "strong", "i", "em", "h1", "h2", "h3", "h4", "h5", "div", "span", "a", "table", "tr", "td", "th", "tbody", "thead"}


def clean_html(s: str) -> str:
    if not s:
        return ""
    s = re.sub(r"(^|>|\n)\s*#{1,4}\s+(?=\S)", r"\1", s)       # stray Markdown headings
    s = re.sub(r"(^|>|\n)\s*#{1,4}\s*(?=<|\n|$)", r"\1", s)
    if "<" not in s:
        s = "".join(f"<p>{p}</p>" for p in re.split(r"\n\s*\n", s.replace("&", "&amp;")) if p.strip()).replace("\n", "<br>")
    return nh3.clean(s, tags=_TAGS, attributes={"a": {"href"}}, url_schemes={"http", "https", "mailto"}, link_rel="noopener noreferrer")


def text_html(text: str) -> str:
    """Pasted plain text, where angle brackets are literal."""
    return "<p>" + text[:100_000].replace("&", "&amp;").replace("<", "&lt;").replace("\n", "<br>") + "</p>" if text.strip() else ""


def plain(s: str) -> str:
    import html
    s = re.sub(r"<(br|/p|/li|/h\d|/div|/tr)[^>]*>", "\n", s or "")
    s = html.unescape(re.sub(r"<[^>]+>", "", s)).replace("\xa0", " ")
    return re.sub(r"\n\s*\n+", "\n\n", s).strip()


def pretty_company(name: str) -> str:
    """Board slugs like 'agility-robotics' become readable names."""
    return name if name != name.lower() or " " in name else re.sub(r"[-_]+", " ", name).title()


def derive(job: dict) -> dict:
    """Everything computed from the raw fields. Called again when a description arrives."""
    given = job["given"]
    desc = job["description"]
    text = plain(desc)
    terms = classify.terms(job["title"], given.get("terms", []), desc)
    locs = [parse_location(l) for l in job["locations"]]
    out = {
        "categories": classify.categories(job["title"], job["category_hint"], text), "terms": terms, "term_past": int(classify.term_past(terms)),
        "levels": classify.levels(job["title"], given.get("degrees", []), desc), "auth": classify.work_auth(given.get("sponsorship", ""), desc),
        "countries": "," + ",".join(sorted({l["country"] for l in locs if l["country"]})) + ",",
        "remote": int(given.get("remote", False) or any(l["remote"] for l in locs)), "skills": sorted(find_skills(job["title"] + "\n" + text)),
    }
    if not desc and (hints := given.get("hints")):
        out["skills"] = sorted({*out["skills"], *hints.get("skills", [])})
        for k in ("levels", "auth", "terms"):
            out[k] = out[k] or hints.get(k) or out[k]
        if out["categories"] == ["other"]:
            out["categories"] = hints.get("categories") or ["other"]
        out["term_past"] = int(classify.term_past(out["terms"]))
    return out


_JSON = ("locations", "categories", "terms", "levels", "skills", "given", "match")


def decode(row) -> dict:
    d = dict(row)
    for k in _JSON:
        if k in d:
            d[k] = json.loads(d[k])
    return d


def _update(c, job_id: int, fields: dict) -> None:
    vals = [json.dumps(v) if isinstance(v, (list, dict)) else v for v in fields.values()]
    c.execute(f"UPDATE jobs SET {','.join(k + '=?' for k in fields)} WHERE id=?", (*vals, job_id))


def resume_skills(c) -> set[str]:
    return {s for r in c.execute("SELECT skills FROM resumes") for s in json.loads(r[0])}


def _breathe(c, i: int) -> None:
    """Release the write lock regularly so the app stays usable during a refresh."""
    if i % 150 == 149:
        c.commit()
        time.sleep(0.01)


class Store:
    """Applies fetch results to the database within one connection."""

    def __init__(self, c):
        self.c, self.profile, self.skills = c, db.profile(c), resume_skills(c)
        self.new = self.closed = self.reopened = 0

    def _find(self, source: str, r: RawJob, canon: str, ckey: str, fuzzy: bool = True) -> tuple[int | None, bool]:
        c = self.c
        if row := c.execute("SELECT job_id FROM job_sources WHERE source=? AND ref=?", (source, r.ref)).fetchone():
            return row[0], True
        if row := c.execute("SELECT job_id FROM job_sources WHERE canon=? LIMIT 1", (canon,)).fetchone():
            return row[0], False
        if not fuzzy:
            return None, False
        cities, terms = city_set(r.locations), set(classify.terms(r.title, r.terms))
        for row in c.execute("""SELECT id,locations,terms FROM jobs j WHERE company_key=? AND title_key=?
                AND NOT EXISTS(SELECT 1 FROM job_sources s WHERE s.job_id=j.id AND s.source=?)""", (ckey, title_key(r.title), source)):
            theirs, their_terms = city_set(json.loads(row["locations"])), set(json.loads(row["terms"]))
            if (cities & theirs or not cities and not theirs) and (not terms or not their_terms or terms & their_terms):
                return row["id"], False
        return None, False

    def upsert(self, source: str, r: RawJob, direct: bool) -> int | None:
        c, canon, ckey = self.c, canonical_url(r.url), company_key(r.company)
        job_id, known = self._find(source, r, canon, ckey)
        if job_id is None:
            if not r.active:
                return None      # no reason to import postings that already closed
            job_id = self.insert(r)
        else:
            self.merge(job_id, r, direct)
        c.execute("""INSERT INTO job_sources(source,ref,job_id,canon,url,direct,active) VALUES(?,?,?,?,?,?,?)
          ON CONFLICT(source,ref) DO UPDATE SET url=excluded.url, canon=excluded.canon, active=excluded.active, misses=0""",
                  (source, r.ref, job_id, canon, r.url, int(direct), int(r.active)))
        return job_id

    def insert(self, r: RawJob, **extra) -> int:
        job = {"company": pretty_company(r.company.strip()), "company_key": company_key(r.company), "title": " ".join(plain(r.title).split()), "title_key": title_key(r.title), "url": r.url,
               "locations": [l for l in r.locations if l], "salary": r.salary, "deadline": r.deadline, "description": clean_html(r.description),
               "category_hint": r.category_hint, "posted_at": r.posted_at, "first_seen": db.now(),
               "given": {"terms": r.terms, "degrees": r.degrees, "sponsorship": r.sponsorship, "remote": r.remote} | ({"hints": r.hints} if r.hints else {})} | extra
        job |= derive(job)
        job |= self._score(job)
        vals = [json.dumps(v) if isinstance(v, (list, dict)) else v for v in job.values()]
        self.new += 1
        return self.c.execute(f"INSERT INTO jobs({','.join(job)}) VALUES({','.join('?' * len(job))})", vals).lastrowid

    def merge(self, job_id: int, r: RawJob, direct: bool) -> None:
        old = decode(self.c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
        new = {}
        if r.description and (direct or not old["description"]):
            d = clean_html(r.description)
            if d != old["description"]:
                new["description"] = d
        if direct:
            locs = [l for l in r.locations if l]
            if r.url != old["url"]: new["url"] = r.url
            title = " ".join(plain(r.title).split())
            if title != old["title"]: new |= {"title": title, "title_key": title_key(title)}
            if locs and locs != old["locations"]: new["locations"] = locs
        for k in ("salary", "deadline", "category_hint", "posted_at"):
            if getattr(r, k) and not old[k]:
                new[k] = getattr(r, k)
        given = dict(old["given"])
        for k in ("terms", "degrees", "sponsorship", "remote"):
            if getattr(r, k) and not given.get(k):
                given[k] = getattr(r, k)
        if r.hints and not old["description"]:
            given["hints"] = r.hints
        if given != old["given"]:
            new["given"] = given
        if new:
            job = old | new
            fresh = derive(job)
            _update(self.c, job_id, new | fresh | self._score(job | fresh))

    def _score(self, job: dict) -> dict:
        m = scoring.score(job, self.profile, self.skills)
        return {"score": m.pop("score"), "match": m}

    def apply(self, res: FetchResult) -> int:
        """Store one source's result, then close postings it no longer lists."""
        touched, refs = set(), set()
        for i, r in enumerate(res.jobs):
            _breathe(self.c, i)
            refs.add(r.ref)
            if job_id := self.upsert(res.source, r, res.direct):
                touched.add(job_id)
        if res.complete and not res.not_modified:
            gone = [(x["ref"], x["job_id"]) for x in self.c.execute("SELECT ref,job_id FROM job_sources WHERE source=? AND active=1", (res.source,)) if x["ref"] not in refs]
            for ref, job_id in gone:
                # Two misses in a row, so one odd response cannot close a posting.
                self.c.execute("UPDATE job_sources SET misses=misses+1, active=(misses+1<2) WHERE source=? AND ref=?", (res.source, ref))
                touched.add(job_id)
        self.settle(touched)
        return len(res.jobs)

    def settle(self, job_ids) -> None:
        """Decide whether each posting is open, and note when that changes."""
        c = self.c
        for job_id in job_ids:
            was, dead = c.execute("SELECT active,link_dead FROM jobs WHERE id=?", (job_id,)).fetchone()
            direct, own, any_ = c.execute("SELECT max(direct),max(active*direct),max(active) FROM job_sources WHERE job_id=?", (job_id,)).fetchone()
            # The company's own board outranks community lists, and so does a link that is gone.
            now = (own if direct else any_ and dead < 2) or 0
            if bool(now) != bool(was):
                c.execute("UPDATE jobs SET active=?, closed_at=? WHERE id=?", (int(bool(now)), None if now else db.now(), job_id))
                if now: self.reopened += 1
                else: self.closed += 1

    def drop_source(self, name: str) -> None:
        """Stop trusting a source that no longer exists. Other sources then decide."""
        ids = {r[0] for r in self.c.execute("SELECT job_id FROM job_sources WHERE source=? AND (active=1 OR direct=1)", (name,))}
        self.c.execute("UPDATE job_sources SET active=0, direct=0 WHERE source=?", (name,))
        self.settle(ids)


def rescore_all() -> int:
    with db.connect() as c:
        s = Store(c)
        rows = c.execute("SELECT id,categories,terms,locations,levels,skills,auth,given,substr(description,1,1) description FROM jobs WHERE active=1").fetchall()
        for n, row in enumerate(rows):
            _breathe(c, n)
            _update(c, row["id"], s._score(decode(row)))
    return len(rows)


def rederive_all() -> int:
    """Re-apply the classification rules to stored postings, after the rules change."""
    with db.connect() as c:
        s = Store(c)
        ids = [r[0] for r in c.execute("SELECT id FROM jobs")]
        for n, i in enumerate(ids):
            _breathe(c, n)
            job = decode(c.execute("SELECT * FROM jobs WHERE id=?", (i,)).fetchone())
            fresh = derive(job)
            _update(c, i, fresh | s._score(job | fresh))
    return len(ids)


def set_description(job_id: int, description: str, **extra) -> None:
    with db.connect() as c:
        s = Store(c)
        job = decode(c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
        new = {"description": clean_html(description)} | {k: v for k, v in extra.items() if v and not job.get(k)}
        job |= new
        fresh = derive(job)
        _update(c, job_id, new | fresh | s._score(job | fresh))


# ------------------------------------------------------------------ watchlist
def load_watchlist() -> dict:
    return yaml.safe_load(config.WATCHLIST.read_text()) or {}


def sync_watchlist() -> None:
    data = load_watchlist()
    found = {company_key(b["company"]): b["board"] for b in registry.load()["boards"]}
    with db.connect() as c:
        c.execute("UPDATE companies SET watch=0")
        for w in data.get("companies") or []:
            c.execute("""INSERT INTO companies(key,name,size,careers_url,watch) VALUES(?,?,?,?,1)
              ON CONFLICT(key) DO UPDATE SET name=excluded.name, size=CASE WHEN excluded.size<>'' THEN excluded.size ELSE size END, careers_url=excluded.careers_url, watch=1""",
                      (company_key(w["name"]), w["name"], w.get("size", ""), w.get("search", "")))
            if b := w.get("board") or found.get(company_key(w["name"])):
                kind, slug = b.split(":", 1)
                if kind not in boards.KINDS:
                    raise ValueError(f"{w['name']}: unknown board kind '{kind}' in companies.yaml")
                c.execute("INSERT INTO boards(kind,slug,company,origin) VALUES(?,?,?,'watchlist') ON CONFLICT(kind,slug) DO UPDATE SET company=excluded.company, origin='watchlist'", (kind, slug, w["name"]))


def learn_boards(c, jobs: list[RawJob]) -> None:
    """Every feed link to a known job board tells us about one more company to poll directly."""
    for r in jobs:
        if b := boards.board_from_url(r.url):
            c.execute("INSERT OR IGNORE INTO boards(kind,slug,company,origin) VALUES(?,?,?,'feed')", (*b, r.company))


# -------------------------------------------------------------------- refresh
class Progress:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = {"running": False, "step": "", "done": 0, "total": 0, "started": 0, "finished": 0, "new": 0, "closed": 0, "reopened": 0, "error": ""}

    def set(self, **kw):
        self.state.update(kw)

    def add(self, s: Store) -> None:
        for k in ("new", "closed", "reopened"):
            self.state[k] += getattr(s, k)


progress = Progress()


def _status(c, name: str, ok: bool, count: int, message: str = "") -> None:
    c.execute("INSERT INTO source_status VALUES(?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET ran_at=excluded.ran_at, ok=excluded.ok, count=CASE WHEN excluded.ok THEN excluded.count ELSE count END, message=excluded.message",
              (name, db.now(), int(ok), count, message[:300]))


def explain(e: BaseException) -> str:
    return str(e) if isinstance(e, Blocked) else f"{type(e).__name__}: {e}"


def _capped(due: list) -> tuple[list, Counter]:
    """Stay under each job board's request limit. Boards left out are the most recently checked, so they go first next time."""
    seen, keep, later = Counter(), [], Counter()
    for b in due:
        seen[b["kind"]] += 1
        if seen[b["kind"]] <= MAX_BOARDS.get(b["kind"], 10**6):
            keep.append(b)
        else:
            later[b["kind"]] += 1
    return keep, later


async def _run(force: bool, links: int = 0) -> None:
    sync_watchlist()
    with db.connect() as c:
        stale = db.get_kv(c, "rules", 0) != RULES
    if stale:
        progress.set(step="Updating tags")
        rederive_all()
    with db.connect() as c:
        db.set_kv(c, "rules", RULES)
    async with Fetcher() as f:
        progress.set(step="Shared update", done=0, total=0)
        from . import snapshot
        await snapshot.sync(f)
        progress.set(step="Community lists", done=0, total=0)
        singles = {x["name"]: feeds.fetch(f, x) for x in registry.load()["feeds"]} | {"amazon": boards.fetch_amazon(f), "hn": hn.fetch(f)}
        results = await asyncio.gather(*singles.values(), return_exceptions=True)
        for name, res in zip(singles, results):
            with db.connect() as c:
                if isinstance(res, BaseException):
                    _status(c, name, False, 0, explain(res)); continue
                s = Store(c)
                s.apply(res)
                learn_boards(c, res.jobs)
                _status(c, name, True, sum(r.active for r in res.jobs))
                progress.add(s)
        with db.connect() as c:
            s = Store(c)
            for x in registry.load()["retired"]:
                if x.get("name"):
                    s.drop_source(x["name"])
                    c.execute("DELETE FROM source_status WHERE name=?", (x["name"],))
            progress.add(s)
        progress.set(step="Startups and funding")
        with db.connect() as c:
            c_profile = db.profile(c)
        for name, job in (("yc", startups.refresh_yc(f)), ("funding", startups.refresh_funding(f)), ("startup-sites", startups.discover_boards(f))):
            try:
                out = await job
                msg = ""
                if name == "funding":
                    out, unclear, errors = out
                    msg = "; ".join(errors)
                    if unclear and c_profile["ai_funding"] and config.api_key():
                        from . import ai
                        events = await asyncio.to_thread(ai.read_headlines, unclear)
                        with db.connect() as c:
                            startups.save_events(c, events)
                with db.connect() as c:
                    _status(c, name, True, out, msg)
            except Exception as e:
                log.warning("%s failed", name, exc_info=True)
                with db.connect() as c:
                    _status(c, name, False, 0, explain(e))

        with db.connect() as c:
            due = c.execute("SELECT * FROM boards WHERE (polled_at IS NULL OR polled_at<?) AND (fails<4 OR polled_at<?) ORDER BY origin='watchlist' DESC, polled_at", (db.now() - (0 if force else BOARD_INTERVAL), db.now() - 7 * 86400)).fetchall()
        due, later = _capped(due)
        progress.set(step="Company job boards", done=0, total=len(due))
        queue: asyncio.Queue = asyncio.Queue()

        async def poll(b):
            try:
                await queue.put((b, *(await boards.fetch_board(f, b["kind"], b["slug"], b["etag"])), None))
            except Exception as e:
                await queue.put((b, None, b["etag"], e))
        tasks = [asyncio.create_task(poll(b)) for b in due]
        failed: dict[str, list[str]] = {}
        for i in range(len(due)):
            b, res, etag, err = await queue.get()
            with db.connect() as c:
                if err:
                    if isinstance(err, Blocked):
                        failed.setdefault(b["kind"], []).append(explain(err))   # the host's refusal says nothing about this board
                    else:
                        c.execute("UPDATE boards SET polled_at=?, fails=fails+1, error=? WHERE kind=? AND slug=?", (db.now(), explain(err)[:200], b["kind"], b["slug"]))
                else:
                    for r in res.jobs:
                        if b["company"]:
                            r.company = b["company"]
                    s = Store(c)
                    s.apply(res)
                    progress.add(s)
                    c.execute("UPDATE boards SET polled_at=?, fails=0, error='', etag=?" + ("" if res.not_modified else f", found={len(res.jobs)}") + " WHERE kind=? AND slug=?", (db.now(), etag, b["kind"], b["slug"]))
            progress.set(done=i + 1)
        await asyncio.gather(*tasks)
        with db.connect() as c:
            s = Store(c)
            for b in c.execute("SELECT kind,slug FROM boards WHERE fails>=4 AND error LIKE '%404%'").fetchall():
                s.drop_source(f"{b['kind']}:{b['slug']}")       # the company left this job board
            progress.add(s)
            for kind in boards.KINDS:
                n, bad, found = c.execute("SELECT count(*), sum(fails>0), sum(found) FROM boards WHERE kind=?", (kind,)).fetchone()
                refused = failed.get(kind, [])
                _status(c, kind, len(refused) <= n * 0.1, found or 0, (f"{refused[0]}; {len(refused)} boards not checked" if refused else f"{n} company boards" + (f", {bad} unavailable" if bad else "") + (f", {later[kind]} left for the next run" if later[kind] else "")))

        await _details(f)
        if links:
            from . import linkcheck
            await linkcheck.run(f, links)
    with db.connect() as c:
        for row in c.execute("SELECT id,terms FROM jobs WHERE active=1").fetchall():
            c.execute("UPDATE jobs SET term_past=? WHERE id=?", (int(classify.term_past(json.loads(row["terms"]))), row["id"]))
        db.set_kv(c, "last_refresh", db.now())
        p = progress.state
        entry = {"at": db.now(), "open": c.execute("SELECT count(*) FROM jobs WHERE active=1").fetchone()[0], "new": p["new"], "closed": p["closed"], "reopened": p["reopened"]}
        db.set_kv(c, "history", (db.get_kv(c, "history", []) + [entry])[-120:])


async def _details(f: Fetcher, limit: int = 1500) -> None:
    """Greenhouse and SmartRecruiters lists omit descriptions, so fetch them for open internships."""
    from .details import fetch_detail
    with db.connect() as c:
        rows = c.execute("""SELECT j.id, s.source, s.ref, s.url FROM jobs j JOIN job_sources s ON s.job_id=j.id WHERE j.active=1 AND j.description='' AND j.detail_tried IS NULL AND j.given NOT LIKE '%"hints"%'
          AND s.direct=1 AND (s.source LIKE 'greenhouse:%' OR s.source LIKE 'smartrecruiters:%') GROUP BY j.id ORDER BY j.score DESC LIMIT ?""", (limit,)).fetchall()
    progress.set(step="Job descriptions", done=0, total=len(rows))
    n = 0

    async def one(r):
        nonlocal n
        try:
            d = await fetch_detail(f, r["source"], r["ref"], r["url"])
            if d:
                set_description(r["id"], **d)
        except Exception as e:
            log.info("detail %s: %s", r["url"], explain(e))
        else:
            with db.connect() as c:
                c.execute("UPDATE jobs SET detail_tried=? WHERE id=?", (db.now(), r["id"]))
        n += 1
        progress.set(done=n)
    await asyncio.gather(*(one(r) for r in rows))


def refresh(force: bool = False, links: int = 0) -> dict:
    """Run one refresh. Returns the final progress state; a second caller returns at once."""
    if not progress.lock.acquire(blocking=False):
        return progress.state
    try:
        progress.set(running=True, step="Starting", done=0, total=0, new=0, closed=0, reopened=0, error="", started=int(time.time()))
        asyncio.run(_run(force, links))
    except Exception as e:
        log.exception("refresh failed")
        progress.set(error=explain(e))
    finally:
        progress.set(running=False, step="", finished=int(time.time()))
        progress.lock.release()
    return progress.state
