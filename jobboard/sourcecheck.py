"""Weekly check of config/sources.yaml: retire dead sources and look for new ones."""
from __future__ import annotations

import asyncio
import random
import re
from collections import Counter
import time
from datetime import date
from urllib.parse import quote, urlparse

from . import config, db, startups
from .http import Blocked, Fetcher, is_public_url
from .models import RawJob
from .normalize import canonical_url, company_key, is_internship
from .pipeline import explain, load_watchlist
from .sources import feeds, registry

RAW = "https://raw.githubusercontent.com"
STRIKES = 2             # failed weekly checks before a source is retired
STALE_DAYS = 45         # a list with nothing newer than this has been abandoned
MIN_STARS = 100         # anyone can publish a list, so new ones need some track record
MIN_JOBS = 40
MIN_NEW = 25            # postings no other source had
MAX_ADDED = 3           # per run, so each change stays easy to review
_ACTIVE_DAYS = 14
SAMPLE = 40
MAX_DEAD = 0.15         # share of a sample of its new links that lead nowhere


def judge(jobs: list[RawJob], known: set[str], now: float) -> dict:
    """Facts about a list that decide whether it is worth reading."""
    open_ = [j for j in jobs if j.active and is_public_url(j.url)]
    dates = [j.posted_at for j in open_ if j.posted_at and j.posted_at < now + 86400]
    hosts = Counter(urlparse(j.url).netloc for j in open_)
    return {"own_site": max(hosts.values()) / len(open_) if open_ else 0, "open": len(open_), "new": len({canonical_url(j.url) for j in open_} - known), "companies": len({company_key(j.company) for j in open_}),
            "age": round((now - max(dates)) / 86400) if dates else None, "bad_links": sum(j.active for j in jobs) - len(open_)}


def problem(q: dict) -> str:
    """Why a source we already read should be considered dead, or ''."""
    if not q["open"]:
        return "lists no open postings"
    if q["age"] is not None and q["age"] > STALE_DAYS:
        return f"newest posting is {q['age']} days old"
    return ""


def verdict(q: dict) -> str:
    """Why a candidate is not good enough to add, or ''."""
    if q["open"] < MIN_JOBS: return f"only {q['open']} open postings"
    if q["age"] is None: return "no posting dates"
    if q["age"] > _ACTIVE_DAYS: return f"newest posting is {q['age']} days old"
    if q["companies"] < 15: return f"only {q['companies']} companies"
    if q["own_site"] > 0.6: return "its links go through its own site, not to employers"
    if q["bad_links"] > q["open"] * 0.05: return "too many unusable links"
    if q["new"] < MIN_NEW: return f"only {q['new']} postings we don't have"
    return ""


def queries(today: date) -> list[str]:
    # Lists for the next summer appear around July.
    y = today.year + (today.month >= 7)
    return [f"summer {y} internships", f"{y} internships", f"internships {y} canada", f"hardware internships {y}", f"business internships {y}", f"summer {y + 1} internships", "topic:internships", f"topic:internship {y}"]


def _repo(url: str) -> str:
    u = urlparse(url)
    return "/".join(u.path.split("/")[1:3]).lower() if u.netloc == "raw.githubusercontent.com" else ""


def feed_name(repo: str, taken: set[str]) -> str:
    """'zapplyjobs/Internships-2027' -> 'zapplyjobs', or longer if that is taken."""
    owner, name = (re.sub(r"[^a-z0-9]+", "-", x.lower()).strip("-") for x in repo.split("/"))
    return owner if owner not in taken else f"{owner}-{name}"


async def _read(f: Fetcher, kind: str, url: str) -> list[RawJob]:
    r = await f.get(url)
    r.raise_for_status()
    return feeds.parse(kind, r)


async def check_existing(f: Fetcher, data: dict, now: float, report: list[str]) -> None:
    """Add a strike to each failing source, clear it on success, and retire at the limit."""
    async def feed(x):
        try:
            return problem(judge(await _read(f, x["kind"], x["url"]), set(), now))
        except Exception as e:
            return explain(e)

    async def news(x):
        try:
            r = await f.get(x["url"])
            r.raise_for_status()
            startups.parse_feed(r.text)
            return "" if "<item" in r.text else "the feed is empty"
        except Exception as e:
            return explain(e)
    for section, check in (("feeds", feed), ("news", news)):
        results = await asyncio.gather(*(check(x) for x in data[section]))
        if len(results) > 2 and all(results):
            report.append(f"- Every source in `{section}` failed, which points to a network problem, so nothing was changed.")
            continue
        keep = []
        for x, why in zip(data[section], results):
            label = x.get("label") or x["url"]
            if not why:
                x.pop("strikes", None); x.pop("struck", None)
            else:
                # Extra runs in the same week must not count as another failed week.
                if not x.get("struck") or (date.fromtimestamp(now) - date.fromisoformat(x["struck"])).days >= 5:
                    x["strikes"] = x.get("strikes", 0) + 1
                    x["struck"] = date.fromtimestamp(now).isoformat()
                if x["strikes"] >= STRIKES:
                    data["retired"].append({k: v for k, v in x.items() if k not in ("strikes", "struck")} | {"reason": why[:160], "on": date.fromtimestamp(now).isoformat()})
                    report.append(f"- **Retired {label}**: {why}")
                    continue
                report.append(f"- Warning for {label}: {why}. It is retired if it fails again next week.")
            keep.append(x)
        data[section] = keep


async def find_feeds(f: Fetcher, data: dict, known: set[str], now: float, report: list[str], today: date) -> None:
    skip = {_repo(x["url"]) for x in data["feeds"] + data["retired"]} | {str(x).lower() for x in data["ignored"]}
    token = config.env("GITHUB_TOKEN")
    head = {"Accept": "application/vnd.github+json"} | ({"Authorization": f"Bearer {token}"} if token else {})
    repos = {}
    for q in queries(today):
        try:
            r = await f.get("https://api.github.com/search/repositories", params={"q": f"{q} archived:false stars:>={MIN_STARS}", "sort": "stars", "per_page": 25}, headers=head)
            r.raise_for_status()
        except Exception as e:
            report.append(f"- Search for \"{q}\" failed: {explain(e)}")
            continue
        for x in r.json()["items"]:
            age = (now - time.mktime(time.strptime(x["pushed_at"], "%Y-%m-%dT%H:%M:%SZ"))) / 86400
            if not x["fork"] and x["full_name"].lower() not in skip and age < _ACTIVE_DAYS and x["stargazers_count"] >= MIN_STARS:
                repos[x["full_name"]] = x

    async def assess(x):
        base = f"{RAW}/{quote(x['full_name'])}/{quote(x['default_branch'])}"
        why = "no list we can read"
        for kind, path in (("listings", ".github/scripts/listings.json"), ("table", "README.md"), ("companies", "README.md")):
            try:
                jobs = [j for j in await _read(f, kind, f"{base}/{path}") if is_internship(j.title)]
            except Blocked as e:
                return x, None, None, None, [], explain(e)
            except Exception:
                continue
            q = judge(jobs, known, now)
            why = verdict(q)
            if not why:
                return x, kind, f"{base}/{path}", q, jobs, ""
        return x, None, None, None, [], why

    async def dead_share(jobs):
        """Share of dead links in a sample. Sites that refuse us say nothing either way."""
        fresh = [j.url for j in jobs if j.active and canonical_url(j.url) not in known]
        async def status(url):
            try:
                return (await f.get(url)).status_code
            except Exception:
                return 0
        codes = await asyncio.gather(*(status(u) for u in random.Random(0).sample(fresh, min(SAMPLE, len(fresh)))))
        told = [c in (404, 410) for c in codes if c == 200 or c in (404, 410)]
        return sum(told) / len(told) if len(told) >= 10 else 0
    results = await asyncio.gather(*(assess(x) for x in repos.values()))
    good = sorted((r for r in results if r[1]), key=lambda r: -r[3]["new"])
    added = 0
    for x, kind, url, _, jobs, _ in good:
        q = judge(jobs, known, now)         # again, because an earlier addition may already cover it
        why = verdict(q) or ("more than enough added this week" if added >= MAX_ADDED else "")
        if not why and (dead := await dead_share(jobs)) > MAX_DEAD:
            why = f"{dead:.0%} of the links we sampled are dead"
        if why:
            report.append(f"- Skipped [{x['full_name']}]({x['html_url']}): {why}")
            continue
        name = feed_name(x["full_name"], {y.get("name") for y in data["feeds"] + data["retired"]} | {"amazon", "hn", "clip", "browser", "yc", "funding", "shared"})
        data["feeds"].append({"name": name, "label": x["full_name"].split("/")[0], "kind": kind, "url": url, "mixed": True, "added": today.isoformat()})
        known |= {canonical_url(j.url) for j in jobs}
        added += 1
        report.append(f"- **Added [{x['full_name']}]({x['html_url']})**: {q['open']:,} open postings, {q['new']:,} of them new to us, {x['stargazers_count']:,} stars")
    for x, kind, _, _, _, why in results:
        if not kind:
            report.append(f"- Skipped [{x['full_name']}]({x['html_url']}): {why}")


async def find_boards(f: Fetcher, data: dict, report: list[str]) -> None:
    """Look for a public job board behind watchlist companies that don't have one yet."""
    have = {company_key(b["company"]) for b in data["boards"]}
    with db.connect() as c:
        have |= {company_key(r[0]) for r in c.execute("SELECT company FROM boards WHERE fails<4")}

    async def one(w):
        name, found = w["name"], None
        try:
            r = await f.get(w["search"])
            if r.status_code < 400:
                found = next(iter(startups.boards_in_page(r.text[:2_000_000], str(r.url))), None)
        except Exception:
            pass
        if not found:
            for slug in dict.fromkeys((re.sub(r"[^a-z0-9]", "", name.lower()), re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"))):
                try:
                    r = await f.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}")
                    # The board states its company's name, so a lookalike slug is not enough.
                    if r.status_code == 200 and company_key(r.json().get("name") or "") == company_key(name):
                        found = ("greenhouse", slug); break
                except Exception:
                    break
        return name, found
    todo = [w for w in load_watchlist().get("companies") or [] if not w.get("board") and w.get("search") and company_key(w["name"]) not in have]
    for name, found in await asyncio.gather(*(one(w) for w in todo)):
        if found:
            data["boards"].append({"company": name, "board": ":".join(found)})
            report.append(f"- **Found a job board for {name}**: `{':'.join(found)}`")


async def _check(data: dict, now: float) -> str:
    today = date.fromtimestamp(now)
    old, new, boards = [], [], []
    with db.connect() as c:
        known = {r[0] for r in c.execute("SELECT canon FROM job_sources WHERE active=1")}
    async with Fetcher() as f:
        await check_existing(f, data, now, old)
        if known:
            await find_feeds(f, data, known, now, new, today)
        else:
            new.append("- Skipped the search, because there are no stored postings to compare new lists with. Run a refresh first.")
        await find_boards(f, data, boards)
    n = len(data["feeds"]), len(data["news"])
    return "\n".join([f"## Source check, {today.isoformat()}", "", f"Now reading {n[0]} community lists and {n[1]} news feeds.", "",
                      "### Current sources", *(old or ["- All working."]), "", "### Search for new lists", *(new or ["- Nothing new found."]),
                      "", "### Watchlist job boards", *(boards or ["- Nothing new found."])]) + "\n"


def run(write: bool = False) -> str:
    data = registry.load()
    report = asyncio.run(_check(data, time.time()))
    if write:
        registry.save(data)
    return report
