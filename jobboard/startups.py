"""Startup coverage: YC companies, funding news, and finding their job boards."""
from __future__ import annotations

import asyncio
import html
import json
import re
import xml.etree.ElementTree as ET

from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

from . import db
from .http import Fetcher, is_public_url
from .normalize import _COUNTRY, US_STATES, company_key
from .sources.boards import board_from_url

_PLACES = set(_COUNTRY) | {v.lower() for v in US_STATES.values()} | {"europe", "africa", "asia", "ontario", "quebec"}
FUNDING_FEEDS = [
    "https://techcrunch.com/category/venture/feed/", "https://techcrunch.com/category/startups/feed/", "https://techcrunch.com/category/startups/feed/?paged=2",
    "https://news.crunchbase.com/feed/", "https://news.crunchbase.com/feed/?paged=2", "https://news.crunchbase.com/feed/?paged=3",
    "https://betakit.com/tag/funding/feed/", "https://betakit.com/feed/", "https://www.therobotreport.com/feed/",
]
_AMT = r"(?:US|USD|C|CAD|CA)?\s?[$€£]\s?(\d[\d,.]*)[\s-]*(billion|million|bn|[bmk])\b"
_VERB = r"(?:raises?|raised|lands?|secures?|closes?|nabs?|bags?|scores?|snags?|corrals?|hauls? in|picks? up|gets|grabs?|pulls? in|announces?|completes?|scoops? up)"
_HEAD = re.compile(rf"^(?P<who>.+?)\s+{_VERB}\s+(?:an?\s+|another\s+|over\s+|more than\s+|nearly\s+|massive\s+|new\s+)*{_AMT}(?P<rest>.*)$", re.I)
_ROUND = re.compile(r"\b(pre-seed|seed|series [a-k]\d?|growth round|bridge)\b", re.I)
_DESC = re.compile(r"\b(startup|company|maker|firm|platform|developer|unicorn|provider|spinout|spinoff|manufacturer|giant|specialist|app|venture-backed|-based)\s+", re.I)
_FUND = re.compile(r"\b(fund|funds|vehicle|capital commitments)\b|\b(capital|ventures|partners)\b\s*$", re.I)
_GENERIC = re.compile(r"\b(startups?|company|companies|investors?|firm|founders?|platform|maker|former|vcs?|developer)\b", re.I)


def _money(num: str, unit: str) -> tuple[float, str]:
    n = float(num.replace(",", "").rstrip("."))
    u = unit[0].lower()
    return n * {"b": 1000, "m": 1, "k": 0.001}[u], f"${n:g}{u.upper()}"


def _strip(s: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s or "")).split())


def parse_headline(title: str, summary: str = "") -> dict | None:
    """'X raises $20M Series A' -> company, amount, round. None if the company is unclear."""
    title = _strip(title)
    m = _HEAD.match(title)
    if not m:
        return None
    who, rest = m["who"].strip(" ,"), m["rest"]
    if _FUND.search(who) or re.search(r"\b(new |its |first |second |third )?funds?\b(?!ing)", rest, re.I):
        return None
    who = re.split(r"[:—]\s+", who)[-1]
    pieces = _DESC.split(who)
    name = pieces[-1].strip(" ,") if len(pieces) > 1 else who
    name = re.sub(r",.*$|^(the|exclusive:?)\s+|[’']s\b.*$", "", name, flags=re.I).strip()
    name = re.sub(r"^(?:[\w.]+ alum-led|[\w.]+-(?:led|founded|backed|based))\s+", "", name)
    if re.match(r"(an?|ex-\w+|former|two|three|four|this|these|how|why|your)\b", name, re.I) or name.lower() in _PLACES or re.search(r"\b(price|bank|engineers|investors|alums?)$", name, re.I):
        return None
    if not name or not name[0].isupper() and not name[0].isdigit() and not re.search(r"[A-Z.]", name) or _GENERIC.search(name) or len(name.split()) > 4:
        # Some outlets name the company only in the summary: "Levven Electronics builds ..."
        s = re.match(r"((?:[A-Z][\w.&-]*\s){1,3})(?:builds|makes|develops|is|has|helps|offers|provides|uses|says)\b", _strip(summary))
        if not s:
            return None
        name = s[1].strip()
        if _GENERIC.search(name) or name.lower() in ("the", "this", "it", "its"):
            return None
    value, amount = _money(m[2], m[3])
    rnd = _ROUND.search(rest)
    return {"company": name, "amount": amount, "millions": value, "round": rnd[1].title() if rnd else ""}


_ORG = re.compile(r'<a[^>]+crunchbase\.com/organization/[^"]+"[^>]*>(.*?)</a>', re.S)


def parse_article(body: str) -> list[dict]:
    """Crunchbase News links each company, then states its round in the same sentence."""
    out: dict[str, dict] = {}
    for para in re.split(r"</p>|</li>", body or ""):
        text = _strip(para)
        lead = re.match(rf"\d+\.\s+(?:\(tied\)\s*)?(.+?)\s*,\s*{_AMT}", text, re.I)
        name = m = None
        if lead:
            name, m = lead[1], (lead[2], lead[3])
        elif org := _ORG.search(para):
            cand = _strip(org[1])
            after = _strip(para[org.start():])
            hit = re.match(rf"{re.escape(cand)}\b[^.]{{0,80}}?\b{_VERB}\b[^.$€£]{{0,40}}{_AMT}(?P<rest>[^.]{{0,60}})", after, re.I)
            if hit and re.search(r"round|series|seed|funding|financing", hit["rest"], re.I) and not re.search(r"\bfund\b", hit["rest"], re.I):
                name, m = cand, (hit[1], hit[2])
        if name and m and len(name.split()) <= 5:
            value, amount = _money(*m)
            rnd = _ROUND.search(text)
            out.setdefault(company_key(name), {"company": name, "amount": amount, "millions": value, "round": rnd[1].title() if rnd else ""})
    return list(out.values())


def parse_feed(xml: str) -> tuple[list[dict], list[dict]]:
    """-> (funding events, headlines that look like funding but were unclear)"""
    events, unclear = [], []
    for item in ET.fromstring(xml).iter("item"):
        title, link = item.findtext("title") or "", item.findtext("link") or ""
        try:
            at = int(parsedate_to_datetime(item.findtext("pubDate") or "").timestamp())
        except (ValueError, TypeError):
            continue
        summary = item.findtext("description") or ""
        found = [e | {"about": re.split(r"\s*The post ", _strip(summary))[0][:220]}] if (e := parse_headline(title, summary)) else []
        # Only the weekly and monthly round-ups. Year-end recaps would make old rounds look new.
        if "crunchbase.com" in link and re.search(r"\bweek|startup deals|deals you may", title, re.I):
            found += parse_article(item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or "")
        for e in found:
            events.append(e | {"at": at, "url": link})
        if not found and re.search(_AMT, title, re.I) and re.search(rf"\b{_VERB}\b", title, re.I) and not re.search(r"\bfunds?\b", title, re.I):
            unclear.append({"title": _strip(title), "summary": _strip(summary)[:400], "url": link, "at": at})
    return events, unclear


def save_events(c, events: list[dict]) -> int:
    n = 0
    for e in events:
        key = company_key(e["company"])
        if not key:
            continue
        label = " ".join(x for x in (e["amount"], e["round"]) if x)
        c.execute("INSERT OR IGNORE INTO companies(key,name) VALUES(?,?)", (key, e["company"]))
        n += c.execute("UPDATE companies SET funded_at=?, funding=?, funding_url=? WHERE key=? AND (funded_at IS NULL OR funded_at<?)",
                       (e["at"], label, e["url"], key, e["at"])).rowcount
        if e.get("about"):
            c.execute("UPDATE companies SET about=? WHERE key=? AND about=''", (e["about"], key))
        # An early round is good evidence of a startup; a $500M round is not.
        if e["round"].lower() in ("pre-seed", "seed", "series a", "series b"):
            c.execute("UPDATE companies SET size='startup' WHERE key=? AND size=''", (key,))
    return n


async def refresh_funding(f: Fetcher) -> tuple[int, list[dict], list[str]]:
    async def one(url):
        r = await f.get(url)
        r.raise_for_status()
        return parse_feed(r.text)
    results = await asyncio.gather(*(one(u) for u in FUNDING_FEEDS), return_exceptions=True)
    events, unclear, errors = [], [], []
    for url, r in zip(FUNDING_FEEDS, results):
        if isinstance(r, Exception):
            errors.append(f"{url.split('/')[2]}: {r}")
        else:
            events += r[0]; unclear += r[1]
    if len(errors) == len(FUNDING_FEEDS):
        raise RuntimeError("; ".join(errors))
    with db.connect() as c:
        save_events(c, events)
        total = c.execute("SELECT count(*) FROM companies WHERE funded_at IS NOT NULL").fetchone()[0]
    return total, list({u["url"]: u for u in unclear}.values()), errors


def size_from_team(n: int | None) -> str:
    return "" if not n else "startup" if n < 200 else "mid" if n < 5000 else "large"


async def refresh_yc(f: Fetcher) -> int:
    r = await f.get("https://yc-oss.github.io/api/companies/hiring.json")
    r.raise_for_status()
    rows = r.json()
    with db.connect() as c:
        c.execute("UPDATE companies SET hiring=0 WHERE yc_batch<>''")
        for y in rows:
            c.execute("""INSERT INTO companies(key,name,size,team_size,website,about,yc_batch,yc_url,location,tags,hiring) VALUES(?,?,?,?,?,?,?,?,?,?,1)
              ON CONFLICT(key) DO UPDATE SET size=CASE WHEN watch=1 AND size<>'' THEN size ELSE excluded.size END, team_size=excluded.team_size, website=excluded.website,
              about=excluded.about, yc_batch=excluded.yc_batch, yc_url=excluded.yc_url, location=excluded.location, tags=excluded.tags, hiring=1""",
                      (company_key(y["name"]), y["name"], size_from_team(y.get("team_size")), y.get("team_size"), y.get("website") or "", y.get("one_liner") or "",
                       y.get("batch") or "", y["url"], y.get("all_locations") or "", json.dumps(y.get("tags") or [])))
    return len(rows)


_LINK = re.compile(r"""(?:https?:)?//[^\s"'<>\\]+""")


def boards_in_page(page: str, base: str) -> list[tuple[str, str]]:
    found = []
    for m in _LINK.finditer(html.unescape(page)):
        try:
            b = board_from_url(urljoin(base, m[0]))
        except ValueError:      # malformed link on the page
            continue
        if b and b not in found:
            found.append(b)
    return found


async def discover_boards(f: Fetcher, limit: int = 120) -> int:
    """Look on startup sites for a link to a job board we can poll."""
    with db.connect() as c:
        rows = c.execute("""SELECT key,name,website FROM companies WHERE website<>'' AND (probed_at IS NULL OR probed_at<?) AND hidden=0
          AND lower(name) NOT IN (SELECT lower(company) FROM boards)
          ORDER BY (funded_at IS NOT NULL) DESC, (tags LIKE '%obot%' OR tags LIKE '%ardware%' OR tags LIKE '%erospace%' OR tags LIKE '%emiconductor%') DESC, yc_batch LIKE '%202%' DESC, key LIMIT ?""",
                         (db.now() - 30 * 86400, limit)).fetchall()

    async def probe(row):
        base = row["website"] if "//" in row["website"] else "https://" + row["website"]
        if not is_public_url(base):
            return row, []
        for path in ("/careers", "/jobs", ""):
            try:
                r = await asyncio.wait_for(f.get(base.rstrip("/") + path), 12)
            except (Exception, asyncio.TimeoutError):
                continue
            if r.status_code < 400 and "html" in r.headers.get("content-type", ""):
                if found := boards_in_page(r.text[:2_000_000], str(r.url)) or [b for b in [board_from_url(str(r.url))] if b]:
                    return row, found[:1]
        return row, []

    sem = asyncio.Semaphore(25)

    async def limited(row):
        async with sem:
            return await probe(row)
    results = await asyncio.gather(*(limited(r) for r in rows))
    n = 0
    with db.connect() as c:
        for row, found in results:
            c.execute("UPDATE companies SET probed_at=? WHERE key=?", (db.now(), row["key"]))
            for kind, slug in found:
                n += c.execute("INSERT OR IGNORE INTO boards(kind,slug,company,origin) VALUES(?,?,?,'startup site')", (kind, slug, row["name"])).rowcount
    return n
