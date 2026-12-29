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
    cell = cell.strip()
    if m := re.fullmatch(r"(\d+)\s*(d|w|mo|h|m)", cell):
        days = {"d": 1, "w": 7, "mo": 30, "h": 0, "m": 0}[m[2]] * int(m[1])
        return int((now - timedelta(days=days)).timestamp())
    for fmt in ("%b %d, %Y", "%Y-%m-%d"):
        try:
            return int(datetime.strptime(cell, fmt).replace(tzinfo=timezone.utc).timestamp())
        except ValueError:
            pass
    return None


def _plain(cell: str) -> str:
    cell = re.sub(r"!\[[^\]]*\]\([^)]*\)|<img[^>]*>", "", cell)
    cell = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", cell)
    cell = re.sub(r"<(?:/?br|/?summary|/?details)\s*/?>", "; ", cell)
    return html.unescape(re.sub(r"<[^>]+>|\*\*", "", cell)).strip(" ;")


_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200B-\u200D]")


def parse_tables(text: str, now: datetime | None = None) -> list[RawJob]:
    """Read markdown tables with company / role / location / link columns."""
    now = now or datetime.now(timezone.utc)
    jobs, cols, company = [], None, ""
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            cols = None
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        low = [_plain(c).lower() for c in cells]
        if "company" in low:
            find = lambda *names: next((i for i, c in enumerate(low) if c in names), None)
            cols = {"title": find("role", "position", "title"), "loc": find("location"), "link": find("apply", "posting", "link", "application", "application/link"),
                    "date": find("date posted", "age", "date", "posted", "added"), "company": low.index("company"), "salary": find("salary", "pay")}
            if cols["link"] is None:
                cols["link"] = cols["title"]      # some lists link the title instead
            continue
        if not cols or None in (cols["title"], cols["link"]) or set("".join(cells)) <= set("-: ") or len(cells) <= cols["link"]:
            continue
        name = _plain(cells[cols["company"]])
        company = company if name in ("↳", "") else name
        links = re.findall(r'href="([^"]+)"|\]\((https?://[^)\s]+)\)', cells[cols["link"]])
        links = [a or b for a, b in links if "shields.io" not in (a or b) and "imgur" not in (a or b)]
        title = " ".join(_EMOJI.sub("", _plain(cells[cols["title"]])).split())
        title, _, pay = title.partition(" · $")
        if not (company and links and title):
            continue
        loc = re.sub(r"\s\+\d+$", "", _plain(cells[cols["loc"]])) if cols["loc"] is not None else ""
        jobs.append(RawJob(
            ref=links[0], company=company, title=title, url=html.unescape(links[0]), locations=[l.strip() for l in loc.split(";") if l.strip()],
            posted_at=_date(_plain(cells[cols["date"]]), now) if cols["date"] is not None and len(cells) > cols["date"] else None,
            salary=_plain(cells[cols["salary"]]) if cols["salary"] is not None else "$" + pay if pay else ""))
    return jobs


def parse(kind: str, r) -> list[RawJob]:
    if kind == "listings":
        return parse_listings("", r.json())
    jobs = parse_tables(r.text)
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
