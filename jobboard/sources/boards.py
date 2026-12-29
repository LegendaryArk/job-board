"""Public job-board APIs that companies publish their own postings through."""
from __future__ import annotations

import html
import re
from datetime import datetime
from urllib.parse import quote, urlparse

from ..http import Fetcher
from ..models import FetchResult, RawJob
from ..normalize import is_internship

KINDS = ("greenhouse", "lever", "ashby", "smartrecruiters", "workable")


def ts(value) -> int | None:
    if isinstance(value, (int, float)):
        return int(value / 1000 if value > 1e11 else value)
    try:
        return int(datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def board_from_url(url: str) -> tuple[str, str] | None:
    """Recognize a job-board link and return (kind, company slug)."""
    u = urlparse(url)
    host, parts = u.netloc.lower(), [p for p in u.path.split("/") if p]
    if host.endswith("greenhouse.io"):
        if m := re.search(r"[?&]for=([\w-]+)", url):
            return "greenhouse", m[1].lower()
        if parts and parts[0] == "v1" and "boards" in parts[:-1]:
            return "greenhouse", parts[parts.index("boards") + 1].lower()
        if parts and parts[0] not in ("embed", "v1"):
            return "greenhouse", parts[0].lower()
    if host in ("jobs.lever.co", "jobs.eu.lever.co") and parts:
        return "lever", parts[0]
    if host == "jobs.ashbyhq.com" and parts:
        return "ashby", parts[0]
    if host in ("jobs.smartrecruiters.com", "careers.smartrecruiters.com") and parts and parts[0] not in ("oneclick-ui", "my-applications"):
        return "smartrecruiters", parts[0]
    if host == "apply.workable.com" and parts and parts[0] not in ("j", "api"):
        return "workable", parts[0]
    return None


def parse_greenhouse(slug: str, data: dict) -> list[RawJob]:
    return [RawJob(ref=str(j["id"]), company=j.get("company_name") or slug, title=j["title"], url=j["absolute_url"],
                   locations=[x.strip() for x in re.split(r";|\s\|\s|\sor\s", (j.get("location") or {}).get("name") or "") if x.strip()],
                   posted_at=ts(j.get("first_published") or j.get("updated_at")), deadline=(j.get("application_deadline") or "")[:10] or None,
                   description=html.unescape(j.get("content") or ""))
            for j in data["jobs"] if is_internship(j["title"])]


def parse_lever(slug: str, data: list) -> list[RawJob]:
    out = []
    for j in data:
        cat = j.get("categories") or {}
        if not is_internship(j["text"], cat.get("commitment") or ""):
            continue
        body = (j.get("description") or "") + "".join(f"<h3>{x['text']}</h3><ul>{x['content']}</ul>" for x in j.get("lists") or []) + (j.get("additional") or "")
        pay = j.get("salaryRange") or {}
        out.append(RawJob(ref=j["id"], company=slug, title=j["text"], url=j["hostedUrl"], locations=cat.get("allLocations") or [cat.get("location") or ""],
                          posted_at=ts(j.get("createdAt")), description=body, remote=j.get("workplaceType") == "remote",
                          salary=f"{pay.get('currency', '')} {pay['min']:,}-{pay['max']:,}".strip() if pay.get("min") and pay.get("max") else ""))
    return out


def parse_ashby(slug: str, data: dict) -> list[RawJob]:
    out = []
    for j in data["jobs"]:
        if not j.get("isListed", True) or not is_internship(j["title"], j.get("employmentType") or ""):
            continue
        locs = [j.get("location") or ""] + [x.get("location") or "" for x in j.get("secondaryLocations") or []]
        out.append(RawJob(ref=j["id"], company=slug, title=j["title"], url=j["jobUrl"], locations=[l for l in locs if l], posted_at=ts(j.get("publishedAt")),
                          description=j.get("descriptionHtml") or "", remote=bool(j.get("isRemote"))))
    return out


def parse_smartrecruiters(slug: str, items: list) -> list[RawJob]:
    out = []
    for j in items:
        if not is_internship(j["name"], (j.get("experienceLevel") or {}).get("id") or ""):
            continue
        loc = j.get("location") or {}
        place = ", ".join(x for x in (loc.get("city"), loc.get("region"), (loc.get("country") or "").upper()) if x)
        out.append(RawJob(ref=j["id"], company=j["company"]["name"], title=j["name"], url=f"https://jobs.smartrecruiters.com/{j['company']['identifier']}/{j['id']}",
                          locations=[place] if place else [], posted_at=ts(j.get("releasedDate")), remote=bool(loc.get("remote"))))
    return out


def parse_workable(slug: str, data: dict) -> list[RawJob]:
    out = []
    for j in data.get("jobs") or []:
        if is_internship(j["title"], j.get("employment_type") or ""):
            out.append(RawJob(ref=j["shortcode"], company=data.get("name") or slug, title=j["title"], url=j["url"], posted_at=ts(j.get("published_on")),
                              locations=[", ".join(x for x in (j.get("city"), j.get("state"), j.get("country")) if x)],
                              description=j.get("description") or "", remote=bool(j.get("telecommuting"))))
    return out


async def fetch_board(f: Fetcher, kind: str, slug: str, etag: str = "") -> tuple[FetchResult, str]:
    """Poll one board. Returns the result and the new ETag."""
    name, s = f"{kind}:{slug}", quote(slug)
    urls = {"greenhouse": f"https://boards-api.greenhouse.io/v1/boards/{s}/jobs", "lever": f"https://api.lever.co/v0/postings/{s}?mode=json",
            "ashby": f"https://api.ashbyhq.com/posting-api/job-board/{s}", "workable": f"https://apply.workable.com/api/v1/widget/accounts/{s}?details=true"}
    if kind == "smartrecruiters":
        items, total = [], 1
        while len(items) < min(total, 1000):
            r = await f.get(f"https://api.smartrecruiters.com/v1/companies/{s}/postings", params={"q": "intern", "limit": 100, "offset": len(items)})
            r.raise_for_status()
            d = r.json()
            total = d["totalFound"]
            if not d["content"]:
                break
            items += d["content"]
        return FetchResult(name, parse_smartrecruiters(slug, items), direct=True, complete=total <= 1000), ""
    r = await f.get(urls[kind], headers={"If-None-Match": etag} if etag else {})
    if r.status_code == 304:
        return FetchResult(name, direct=True, not_modified=True), etag
    r.raise_for_status()
    parse = {"greenhouse": parse_greenhouse, "lever": parse_lever, "ashby": parse_ashby, "workable": parse_workable}[kind]
    return FetchResult(name, parse(slug, r.json()), direct=True), r.headers.get("etag", "")


async def fetch_amazon(f: Fetcher) -> FetchResult:
    jobs, offset, hits = [], 0, 1
    while offset < min(hits, 2000):
        r = await f.get("https://www.amazon.jobs/en/search.json", params={"base_query": "intern", "result_limit": 100, "offset": offset, "sort": "recent"})
        r.raise_for_status()
        d = r.json()
        hits = d["hits"]
        if not d["jobs"]:
            break
        jobs += parse_amazon(d)
        offset += 100
    return FetchResult("amazon", jobs, direct=True, complete=hits <= 2000)


def parse_amazon(d: dict) -> list[RawJob]:
    out = []
    for j in d["jobs"]:
        if not is_internship(j["title"]):
            continue
        try:
            posted = int(datetime.strptime(" ".join(j["posted_date"].split()), "%B %d, %Y").timestamp())
        except (ValueError, KeyError, AttributeError):
            posted = None
        place = ", ".join(x for x in (j.get("city"), j.get("state"), j.get("country_code")) if x)
        body = f"{j.get('description') or ''}<h3>Basic qualifications</h3>{j.get('basic_qualifications') or ''}<h3>Preferred qualifications</h3>{j.get('preferred_qualifications') or ''}"
        out.append(RawJob(ref=str(j["id_icims"]), company="Amazon", title=j["title"], url="https://www.amazon.jobs" + j["job_path"], locations=[place], posted_at=posted, description=body))
    return out
