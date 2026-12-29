"""Community-maintained internship lists."""
from __future__ import annotations

import html
import re
from datetime import datetime, timedelta, timezone

from ..http import Fetcher
from ..models import FetchResult, RawJob
from ..normalize import is_internship


def parse_listings(name: str, data: list[dict]) -> list[RawJob]:
    jobs = []
    for x in data:
        if not x.get("url") or not x.get("title"):
            continue
        season = x.get("season")
        jobs.append(RawJob(
            ref=x["id"], company=x["company_name"], title=x["title"], url=x["url"], locations=x.get("locations") or [],
            posted_at=x.get("date_posted"), terms=[t for t in x.get("terms") or [] if t != "N/A"] or ([season] if season else []),
            degrees=x.get("degrees") or [], sponsorship=x.get("sponsorship") or "", category_hint=x.get("category") or "",
            active=bool(x.get("active")) and x.get("is_visible", True)))
    return jobs


def _date(cell: str, now: datetime) -> int | None:
    cell = _EMOJI.sub("", cell).split(";")[0].strip(" *").lower().removeprefix("found ")
    if cell in ("today", "yesterday", "just now"):
        return int((now - timedelta(days=cell == "yesterday")).timestamp())
    cell = re.sub(r"^(\d+) (day|week|month|hour|minute)s? ago$", lambda m: m[1] + {"day": "d", "week": "w", "month": "mo", "hour": "h", "minute": "m"}[m[2]], cell)
    if m := re.fullmatch(r"(\d+)\s*(d|w|mo|h|m)", cell):
        days = {"d": 1, "w": 7, "mo": 30, "h": 0, "m": 0}[m[2]] * int(m[1])
        return int((now - timedelta(days=days)).timestamp())
    for fmt in ("%b %d, %Y", "%Y-%m-%d"):
        try:
            return int(datetime.strptime(cell, fmt).replace(tzinfo=timezone.utc).timestamp())
        except ValueError:
            pass
    try:        # "Dec 28": the latest one that isn't in the future
        d = datetime.strptime(f"{cell} {now.year}", "%b %d %Y").replace(tzinfo=timezone.utc)
        return int((d if d <= now + timedelta(days=1) else d.replace(year=now.year - 1)).timestamp())
    except ValueError:
        return None


def _plain(cell: str) -> str:
    cell = re.sub(r"!\[[^\]]*\]\([^)]*\)|<img[^>]*>", "", cell)
    cell = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", cell)
    cell = re.sub(r"<(?:/?br|/?summary|/?details)\s*/?>", "; ", cell)
    text = html.unescape(re.sub(r"<[^>]+>|\*\*", "", cell)).replace("\xa0", " ").replace("\u2060", "")
    return text.strip(" ;")


_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200B-\u200D]")


_CLOSED = re.compile(r"\b(closed|expired|inactive|archived?)\b", re.I)
_PAY = re.compile(r"[$€£]\s?\d")
_COLUMNS = {
    "title": ("role", "position", "title"), "loc": ("location", "locations", "where and pay"),
    "link": ("apply", "posting", "link", "application", "application/link"), "date": ("date posted", "age", "date", "posted", "added", "date added"),
    "company": ("company",), "salary": ("salary", "pay"), "status": ("status",), "deadline": ("deadline",), "term": ("term",),
}


def parse_tables(text: str, now: datetime | None = None, by_company: bool = False) -> list[RawJob]:
    """Read markdown tables with company / role / location / link columns.

    by_company: each company has its own heading and table, with no company column.
    """
    now = now or datetime.now(timezone.utc)
    jobs, cols, company, heading, closed = [], None, "", "", False
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            cols = None
            if line.startswith("#") or "<summary" in line:
                heading = _plain(line.lstrip("# "))
                closed = bool(_CLOSED.search(heading))
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", re.sub(r"(?<!\\)\|$", "", line.strip()[1:]))]
        low = [_plain(c).lower() for c in cells]
        if "company" in low or (by_company and not cols and any(c in _COLUMNS["title"] for c in low)):
            cols = {k: next((i for i, c in enumerate(low) if c in names), None) for k, names in _COLUMNS.items()}
            if cols["link"] is None:
                cols["link"] = cols["title"]      # some lists link the title instead
            continue
        if not cols or None in (cols["title"], cols["link"]) or set("".join(cells)) <= set("-: ") or len(cells) <= cols["link"]:
            continue
        cell = lambda k: cells[cols[k]] if cols[k] is not None and cols[k] < len(cells) else ""
        name = heading if by_company else " ".join(_EMOJI.sub("", _plain(cell("company"))).split())
        company = company if name in ("↳", "") else name
        links = re.findall(r'href="([^"]+)"|\]\(<?(https?://[^)\s>]+)>?\)', cell("link"))
        links = [a or b for a, b in links if "shields.io" not in (a or b) and "imgur" not in (a or b)]
        title = " ".join(_EMOJI.sub("", _plain(re.sub(r"<sub>.*?</sub>|`[^`]*`", "", cell("title")))).split())
        title, _, pay = re.sub(r"^NEW (?=\S)", "", title).partition(" · $")
        if not (company and links and title):
            continue
        places = [l.strip() for l in re.sub(r"\s\+\d+$", "", _plain(cell("loc"))).split(";")]
        salary = _plain(cell("salary")) or ("$" + pay if pay else "") or next((l for l in places if _PAY.search(l)), "")
        deadline = _plain(cell("deadline"))
        jobs.append(RawJob(
            ref=links[0], company=company, title=title, url=html.unescape(links[0]), locations=[l for l in places if l.strip("-—") and not _PAY.search(l)],
            posted_at=_date(_plain(cell("date")), now), salary=salary.strip("-— "), active=not (closed or _CLOSED.search(cell("status"))),
            terms=re.findall(r"\b(?:Spring|Summer|Fall|Winter) 20\d\d\b", _plain(cell("term"))),
            deadline=deadline if re.fullmatch(r"\d{4}-\d\d-\d\d", deadline) else None))
    return jobs


def parse(kind: str, r) -> list[RawJob]:
    """kind: listings (Simplify's JSON), table (Markdown) or companies (Markdown, one table per company)."""
    if kind == "listings":
        return parse_listings("", r.json())
    jobs = parse_tables(r.text, by_company=kind == "companies")
    if not jobs:
        raise ValueError("no table rows found; the list's format may have changed")
    return jobs


async def fetch(f: Fetcher, feed: dict) -> FetchResult:
    r = await f.get(feed["url"])
    r.raise_for_status()
    jobs = parse(feed["kind"], r)
    if feed.get("mixed"):
        jobs = [j for j in jobs if is_internship(j.title)]
    return FetchResult(feed["name"], jobs)
