"""Read watchlist career pages in a normal, visible Chrome window.

This is an ordinary browser session, one page at a time. It does not disguise
itself or work around refusals: when a site blocks it, the site is marked blocked
and left alone for a day.
"""
from __future__ import annotations

import re
import time

from . import config, db, pipeline
from .models import FetchResult, RawJob
from .normalize import canonical_url, city_in_title, is_internship

COOLDOWN = 24 * 3600
_REFUSED = re.compile(r"access denied|unusual traffic|are you (a )?(human|robot)|verify you are (a )?human|captcha|too many requests|request blocked|temporarily blocked", re.I)
_COLLECT = """() => [...document.querySelectorAll('a[href]')].map(a => {
  const row = a.closest('li, tr, article, [role=listitem], [class*=result], [class*=card], [class*=job]') || a.parentElement;
  return {title: (a.innerText || a.getAttribute('aria-label') || '').trim(), url: a.href, row: (row ? row.innerText : '').slice(0, 400)};
})"""
_LOC = re.compile(r"\b[A-Z][\w.'’ -]+,\s*(?:[A-Z]{2}\b|[A-Z][a-z]+(?: [A-Z][a-z]+)*)(?:,\s*[A-Z][\w ]+)?")


def extract(company: str, links: list[dict]) -> list[RawJob]:
    jobs = {}
    for l in links:
        title = l["title"].split("\n")[0].strip()
        if not 8 <= len(title) <= 160 or not is_internship(title) or not l["url"].startswith("http"):
            continue
        if re.match(r"(all |view |search |browse |our |student|internships?( programs?)?$|early career)", title, re.I):
            continue
        rest = l["row"].replace(title, " ")
        loc = _LOC.search(rest)
        where = " ".join(loc[0].split()) if loc else ""
        if not where and "myworkdayjobs.com" in l["url"] and (m := re.search(r"/job/([^/]+)/", l["url"])):
            where = m[1].replace("-", ", ")       # Workday puts "Armenia-Yerevan" in the link
        where = where or city_in_title(title)
        ref = canonical_url(l["url"])
        jobs.setdefault(ref, RawJob(ref=ref, company=company, title=title, url=l["url"], locations=[where] if where else []))
    return list(jobs.values())


def _visit(page, name: str, url: str) -> tuple[str, list[RawJob], str]:
    try:
        resp = page.goto(url, wait_until="domcontentloaded", timeout=40000)
        try:
            page.wait_for_load_state("networkidle", timeout=12000)
        except Exception:
            pass     # some sites never go idle
        page.wait_for_timeout(2500)
        code = resp.status if resp else 0
        text = page.inner_text("body")[:5000]
        if code in (401, 403, 429) or (_REFUSED.search(text) and len(text) < 2500):
            return "blocked", [], f"The site refused the browser (HTTP {code})."
        if code >= 400:
            return "error", [], f"The page returned HTTP {code}."
        jobs = {j.ref: j for j in extract(name, page.evaluate(_COLLECT))}
        for _ in range(4):      # a few more pages, at a reading pace
            nxt = page.locator("a[aria-label*='next' i]:visible, button[aria-label*='next' i]:visible").first
            if not nxt.count() or not nxt.is_enabled():
                break
            nxt.click(timeout=5000)
            page.wait_for_timeout(3500)
            more = {j.ref: j for j in extract(name, page.evaluate(_COLLECT))}
            if not more.keys() - jobs.keys():
                break
            jobs |= more
        return "ok", list(jobs.values()), "" if jobs else "The page loaded, but no internship links were found."
    except Exception as e:
        return "error", [], str(e).splitlines()[0][:200]


def run(force: bool = False) -> list[dict]:
    from playwright.sync_api import sync_playwright
    sites = [w for w in pipeline.load_watchlist().get("companies") or [] if w.get("browser")]
    out = []
    with db.connect() as c:
        state = db.get_kv(c, "browser_sites", {})
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(str(config.DATA / "chrome-profile"), channel="chrome", headless=False, no_viewport=True)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            for w in sites:
                prev = state.get(w["name"], {})
                if not force and prev.get("status") == "blocked" and time.time() - prev["at"] < COOLDOWN:
                    out.append({"company": w["name"], **prev, "message": "Blocked earlier; waiting a day before trying again."})
                    continue
                status, jobs, msg = _visit(page, w["name"], w["browser"])
                row = {"status": status, "count": len(jobs), "message": msg, "at": int(time.time())}
                state[w["name"]] = row
                out.append({"company": w["name"], **row})
                with db.connect() as c:
                    if jobs:
                        s = pipeline.Store(c)
                        # Only the first pages were read, so a missing posting may still be open.
                        s.apply(FetchResult(f"browser:{w['name']}", jobs, complete=False))
                    db.set_kv(c, "browser_sites", state)
        finally:
            ctx.close()
    return out
