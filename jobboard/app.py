"""Local web app."""
from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import re
import shutil
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import ai, classify, config, db, pipeline
from .http import Blocked, Fetcher
from .letters import service as letters
from .models import RawJob
from .normalize import canonical_url
from .resume import bank as bankmod, compile as texc, importer, latex, tailor
from .skills import find_skills
from .sources import registry

STATIC = Path(__file__).parent / "static"
REFRESH_EVERY = 6 * 3600
STATUSES = ("saved", "applied", "assessment", "interview", "offer", "rejected")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init()
    pipeline.sync_watchlist()

    async def keep_fresh():
        while True:
            with db.connect() as c:
                last, ready = db.get_kv(c, "last_refresh", 0), db.profile(c)["setup_done"]
            if ready and db.now() - last > REFRESH_EVERY:
                threading.Thread(target=pipeline.refresh, daemon=True).start()
            await asyncio.sleep(600)
    task = asyncio.create_task(keep_fresh())
    yield
    task.cancel()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def guard(request: Request, call_next):
    """Only this computer's own browser tab may use the app, whatever other sites try."""
    host = (request.headers.get("host") or "").rsplit(":", 1)[0]
    if host not in ("127.0.0.1", "localhost"):
        return JSONResponse({"detail": "Bad host"}, 403)
    if request.method not in ("GET", "HEAD"):
        origin = request.headers.get("origin")
        if origin and urlparse(origin).netloc != request.headers.get("host") or request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
            return JSONResponse({"detail": "Cross-site request refused"}, 403)
    r = await call_next(request)
    r.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-src 'self'; frame-ancestors 'self'; form-action 'self'; base-uri 'none'"
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers.setdefault("Cache-Control", "no-cache")
    return r


@app.exception_handler(ai.AIError)
def ai_error(_, e):
    return JSONResponse({"detail": str(e)}, 502)


def claude(fn, *a, **k):
    try:
        return fn(*a, **k)
    except Exception as e:
        raise HTTPException(502, ai.describe(e))


# --------------------------------------------------------------------- state
@app.get("/api/state")
def state():
    wl = pipeline.load_watchlist()
    with db.connect() as c:
        sites = db.get_kv(c, "browser_sites", {})
        term_rows = c.execute("SELECT DISTINCT terms FROM jobs WHERE active=1 AND term_past=0").fetchall()
        return {
            "profile": db.profile(c), "progress": pipeline.progress.state, "last_refresh": db.get_kv(c, "last_refresh"), "previous_visit": db.get_kv(c, "visits", {}).get("previous"),
            "sources": [dict(r) for r in c.execute("SELECT * FROM source_status ORDER BY name")], "searches": db.get_kv(c, "searches", []),
            "resumes": [dict(r) | {"skills": json.loads(r["skills"])} for r in c.execute("SELECT id,name,kind,source,skills,updated_at FROM resumes ORDER BY name")],
            "source_labels": registry.labels(), "categories": classify.CATEGORIES, "terms": sorted({t for r in term_rows for t in json.loads(r[0]) if not classify.term_past([t])} or classify.upcoming_terms(), key=lambda t: (t.split()[1], ["Winter", "Spring", "Summer", "Fall"].index(t.split()[0]))),
            "open": c.execute("SELECT count(*) FROM jobs WHERE active=1").fetchone()[0], "browser_sites": sites,
            "watchlist": [{"name": w["name"], "search": w.get("search", ""), "browser": bool(w.get("browser")), "open": c.execute("SELECT count(*) FROM jobs WHERE active=1 AND company_key=?", (pipeline.company_key(w["name"]),)).fetchone()[0]} for w in wl.get("companies") or []],
            "manual_sites": wl.get("manual_sites") or [], "hidden_companies": [dict(r) for r in c.execute("SELECT key,name FROM companies WHERE hidden=1 ORDER BY name")],
            "tools": {"ai": bool(config.api_key()), "latex": texc.available(), "office": bool(shutil.which("soffice") or shutil.which("libreoffice"))},
            "model": config.MODEL, "spent": c.execute("SELECT coalesce(sum(cost),0) FROM ai_usage").fetchone()[0], "custom_template": letters.current_template()[1],
        }


@app.post("/api/visit")
def visit():
    with db.connect() as c:
        v = db.get_kv(c, "visits", {})
        if db.now() - v.get("last", 0) > 1800:
            v["previous"] = v.get("last")
        v["last"] = db.now()
        db.set_kv(c, "visits", v)
    return v


@app.get("/api/progress")
def get_progress():
    return pipeline.progress.state


@app.post("/api/refresh")
def start_refresh():
    threading.Thread(target=pipeline.refresh, daemon=True).start()
    return {"ok": True}


_browser_lock = threading.Lock()


@app.post("/api/browser")
def browser_sites():
    from . import browser
    if not _browser_lock.acquire(blocking=False):
        raise HTTPException(409, "A browser check is already running.")
    try:
        return browser.run()
    except Exception as e:
        raise HTTPException(500, f"Couldn't open Chrome: {str(e).splitlines()[0]}")
    finally:
        _browser_lock.release()


class Profile(BaseModel):
    first_name: str = ""
    last_name: str = ""
    categories: list[str] = []
    terms: list[str] = []
    countries: list[str] = []
    cities: list[str] = []
    level: str = ""
    authorized: list[str] = []
    us_person: bool = False
    answers: list[dict] = []
    ai_funding: bool = False
    setup_done: bool = True


@app.put("/api/profile")
def put_profile(p: Profile):
    with db.connect() as c:
        db.set_kv(c, "profile", p.model_dump())
    return {"rescored": pipeline.rescore_all()}


@app.put("/api/searches")
def put_searches(items: list[dict]):
    with db.connect() as c:
        db.set_kv(c, "searches", [{"name": str(i["name"])[:80], "query": str(i["query"])[:2000]} for i in items][:50])
    return {"ok": True}


# ---------------------------------------------------------------------- jobs
_ORDER = {
    "match": "j.score DESC, coalesce(j.posted_at,j.first_seen) DESC", "newest": "coalesce(j.posted_at,j.first_seen) DESC, j.score DESC",
    "company": "j.company COLLATE NOCASE, j.score DESC", "deadline": "j.deadline IS NULL OR j.deadline<date('now'), j.deadline, j.score DESC",
    "funded": "co.funded_at IS NULL, co.funded_at DESC, j.score DESC",
}


def _split(v: str) -> list[str]:
    return [x for x in v.split(",") if x]


def _any(col: str, values: list[str], args: list) -> str:
    args += [f'%"{v}"%' for v in values]
    return "(" + " OR ".join([f"{col} LIKE ?"] * len(values)) + ")"


@app.get("/api/jobs")
def list_jobs(q: str = "", category: str = "", term: str = "", country: str = "", place: str = "", remote: bool = False, size: str = "", funded: bool = False,
              posted: int = 0, level: str = "", auth: str = "", source: str = "", status: str = "", company: str = "", new: bool = False, min_score: int = 0,
              closed: bool = False, hidden: bool = False, past: bool = False, sort: str = "match", offset: int = 0, limit: int = 60):
    where, args = [], []
    where.append("j.hidden=1" if hidden else "j.hidden=0 AND coalesce(co.hidden,0)=0")
    if not closed and not status:
        where.append("j.active=1")
    if not past and not status:
        where.append("j.term_past=0")
    if words := re.findall(r"[\w+#.]+", q):
        where.append("j.id IN (SELECT rowid FROM jobs_fts WHERE jobs_fts MATCH ?)")
        args.append(" ".join(f'"{w}"' + ("*" if len(w) > 2 else "") for w in words))
    if v := _split(category): where.append(_any("j.categories", v, args))
    if v := _split(term):
        parts = [_any("j.terms", [t for t in v if t != "none"], args)] if any(t != "none" for t in v) else []
        where.append("(" + " OR ".join(parts + (["j.terms='[]'"] if "none" in v else [])) + ")")
    if v := _split(country):
        parts = []
        for x in v:
            if x == "none": parts.append("j.countries=',,'")
            else: parts.append("j.countries LIKE ?"); args.append(f"%,{x},%")
        where.append("(" + " OR ".join(parts) + ")")
    if place: where.append("j.locations LIKE ?"); args.append(f"%{place}%")
    if remote: where.append("j.remote=1")
    if v := _split(size):
        parts = [f"coalesce(co.size,'') IN ({','.join('?' * len(v))})"]
        args += ["" if x == "unknown" else x for x in v]
        where.append(parts[0])
    if funded: where.append("co.funded_at>?"); args.append(db.now() - 183 * 86400)
    if posted: where.append("coalesce(j.posted_at,j.first_seen)>?"); args.append(db.now() - posted * 86400)
    if v := _split(level): where.append("(" + _any("j.levels", v, args) + " OR j.levels='[]')")
    if auth == "hide_us": where.append("j.auth<>'us_person'")
    if auth == "hide_both": where.append("j.auth NOT IN ('us_person','no_sponsor')")
    if v := _split(source):
        parts = []
        for x in v:
            parts.append("s.source=? OR s.source LIKE ?"); args += [x, x + ":%"]
        where.append("EXISTS(SELECT 1 FROM job_sources s WHERE s.job_id=j.id AND (" + " OR ".join(parts) + "))")
    if status == "none": where.append("a.status IS NULL AND j.active=1")
    elif v := _split(status): where.append(f"a.status IN ({','.join('?' * len(v))})"); args += v
    if company: where.append("j.company_key=?"); args.append(company)
    if min_score: where.append("j.score>=?"); args.append(min_score)
    with db.connect() as c:
        prev = db.get_kv(c, "visits", {}).get("previous")
        if new: where.append("j.first_seen>?"); args.append(prev or db.now())
        base = f"FROM jobs j LEFT JOIN companies co ON co.key=j.company_key LEFT JOIN applications a ON a.job_id=j.id WHERE {' AND '.join(where)}"
        total = c.execute(f"SELECT count(*) {base}", args).fetchone()[0]
        rows = c.execute(f"""SELECT j.id,j.company,j.company_key,j.title,j.locations,j.remote,j.categories,j.terms,j.auth,j.salary,j.deadline,j.posted_at,j.first_seen,j.active,j.score,
            j.description<>'' has_desc,co.size,co.funding,co.funded_at,co.yc_batch,a.status {base} ORDER BY {_ORDER.get(sort, _ORDER['match'])}, j.id LIMIT ? OFFSET ?""", (*args, min(limit, 200), offset)).fetchall()
    return {"total": total, "jobs": [pipeline.decode(r) | {"new": bool(prev and r["first_seen"] > prev)} for r in rows]}


def _job(c, job_id: int) -> dict:
    row = c.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not row:
        raise HTTPException(404, "That posting no longer exists.")
    return pipeline.decode(row)


@app.get("/api/jobs/{job_id}")
def get_job(job_id: int):
    with db.connect() as c:
        j = _job(c, job_id)
        co = c.execute("SELECT * FROM companies WHERE key=?", (j["company_key"],)).fetchone()
        a = c.execute("SELECT * FROM applications WHERE job_id=?", (job_id,)).fetchone()
        return j | {
            "links": [dict(r) for r in c.execute("SELECT source,url,direct,active FROM job_sources WHERE job_id=? ORDER BY direct DESC, source", (job_id,))],
            "company_info": dict(co) if co else None, "application": dict(a) if a else None,
            "documents": [dict(r) | {"content": None} for r in c.execute("SELECT * FROM documents WHERE job_id=? ORDER BY id DESC", (job_id,))],
            "events": [dict(r) for r in c.execute("SELECT at,status FROM app_events WHERE job_id=? ORDER BY id", (job_id,))],
            "others": c.execute("SELECT count(*) FROM jobs WHERE company_key=? AND active=1 AND id<>?", (j["company_key"], job_id)).fetchone()[0]}


@app.post("/api/jobs/{job_id}/detail")
async def load_detail(job_id: int):
    """Fetch a missing description when a posting is opened."""
    from .details import fetch_detail
    with db.connect() as c:
        j = _job(c, job_id)
        srcs = c.execute("SELECT source,ref,url FROM job_sources WHERE job_id=? ORDER BY direct DESC", (job_id,)).fetchall()
        if j["description"]:
            return {"found": True}
        if j["detail_tried"] and db.now() - j["detail_tried"] < 86400:
            return {"found": False, "message": "This site doesn't share the description with the app."}
    msg, tried = "This site doesn't share the description with the app.", set()
    async with Fetcher() as f:
        for s in srcs:
            if canonical_url(s["url"]) in tried:
                continue
            tried.add(canonical_url(s["url"]))
            try:
                d = await asyncio.wait_for(fetch_detail(f, s["source"], s["ref"], s["url"]), 20)
            except Blocked as e:
                msg = f"{e}."; continue
            except Exception:
                msg = "The posting's site didn't respond."; continue
            if d and d["description"]:
                await asyncio.to_thread(pipeline.set_description, job_id, **d)
                return {"found": True}
    with db.connect() as c:
        c.execute("UPDATE jobs SET detail_tried=? WHERE id=?", (db.now(), job_id))
    return {"found": False, "message": msg}


class Text(BaseModel):
    text: str


@app.put("/api/jobs/{job_id}/description")
def paste_description(job_id: int, body: Text):
    if not body.text.strip():
        raise HTTPException(400, "Paste the description first.")
    with db.connect() as c:
        _job(c, job_id)
    pipeline.set_description(job_id, pipeline.text_html(body.text))
    return {"ok": True}


class Flag(BaseModel):
    hidden: bool


@app.put("/api/jobs/{job_id}/hidden")
def hide_job(job_id: int, body: Flag):
    with db.connect() as c:
        c.execute("UPDATE jobs SET hidden=? WHERE id=?", (int(body.hidden), job_id))
    return {"ok": True}


@app.put("/api/companies/{key}/hidden")
def hide_company(key: str, body: Flag):
    with db.connect() as c:
        r = c.execute("SELECT company FROM jobs WHERE company_key=? LIMIT 1", (key,)).fetchone()
        c.execute("INSERT INTO companies(key,name,hidden) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET hidden=excluded.hidden", (key, r[0] if r else key, int(body.hidden)))
    return {"ok": True}


@app.get("/api/companies")
def companies(q: str = "", view: str = "funded", hardware: bool = False, offset: int = 0):
    where, args = ["co.hidden=0"], []
    where.append({"funded": f"co.funded_at>{db.now() - 183 * 86400}", "yc": "co.yc_batch<>'' AND co.hiring=1"}.get(view, "(co.funded_at IS NOT NULL OR co.yc_batch<>'')"))
    if q: where.append("(co.name LIKE ? OR co.about LIKE ? OR co.tags LIKE ? OR co.location LIKE ?)"); args += [f"%{q}%"] * 4
    if hardware:
        where.append("(" + " OR ".join(["co.tags LIKE ? OR co.about LIKE ?"] * 7) + ")")
        for w in ("robot", "hardware", "drone", "semiconductor", "aerospace", "manufactur", "sensor"):
            args += [f"%{w}%"] * 2
    with db.connect() as c:
        total = c.execute(f"SELECT count(*) FROM companies co WHERE {' AND '.join(where)}", args).fetchone()[0]
        rows = c.execute(f"""SELECT co.*,(SELECT count(*) FROM jobs j WHERE j.company_key=co.key AND j.active=1 AND j.hidden=0 AND j.term_past=0) open FROM companies co WHERE {' AND '.join(where)}
          ORDER BY {'co.funded_at DESC' if view == 'funded' else 'open DESC, co.funded_at DESC, co.name'} LIMIT 60 OFFSET ?""", (*args, offset)).fetchall()
    return {"total": total, "companies": [dict(r) | {"tags": json.loads(r["tags"])} for r in rows]}


# -------------------------------------------------------------- applications
class Application(BaseModel):
    status: str
    notes: str = ""
    applied_on: str | None = None
    follow_up: str | None = None


@app.put("/api/jobs/{job_id}/application")
def put_application(job_id: int, a: Application):
    if a.status not in STATUSES:
        raise HTTPException(400, "Unknown status.")
    with db.connect() as c:
        _job(c, job_id)
        old = c.execute("SELECT status FROM applications WHERE job_id=?", (job_id,)).fetchone()
        c.execute("""INSERT INTO applications VALUES(?,?,?,?,?,?) ON CONFLICT(job_id) DO UPDATE SET status=excluded.status, notes=excluded.notes, applied_on=excluded.applied_on,
          follow_up=excluded.follow_up, updated_at=excluded.updated_at""", (job_id, a.status, a.notes, a.applied_on or None, a.follow_up or None, db.now()))
        if not old or old[0] != a.status:
            c.execute("INSERT INTO app_events(job_id,at,status) VALUES(?,?,?)", (job_id, db.now(), a.status))
            if a.status == "applied":     # remember exactly what was sent
                c.execute("UPDATE documents SET used=1 WHERE id IN (SELECT max(id) FROM documents WHERE job_id=? AND filename<>'' GROUP BY kind)", (job_id,))
    return {"ok": True}


@app.delete("/api/jobs/{job_id}/application")
def delete_application(job_id: int):
    with db.connect() as c:
        c.execute("DELETE FROM applications WHERE job_id=?", (job_id,))
    return {"ok": True}


def _applications(c):
    return [pipeline.decode(r) for r in c.execute("""SELECT a.*,j.company,j.title,j.url,j.locations,j.terms,j.active,j.score,j.deadline FROM applications a JOIN jobs j ON j.id=a.job_id ORDER BY a.updated_at DESC""")]


@app.get("/api/applications")
def applications():
    with db.connect() as c:
        return _applications(c)


@app.get("/api/applications.csv")
def applications_csv():
    with db.connect() as c:
        rows = _applications(c)
    b = io.StringIO()
    w = csv.writer(b)
    w.writerow(["Company", "Title", "Status", "Applied on", "Follow up", "Locations", "Terms", "Link", "Notes"])
    # A leading = + - @ would run as a formula when opened in a spreadsheet.
    cell = lambda v: "'" + v if v[:1] in "=+-@\t" and v else v
    for r in rows:
        w.writerow([cell(str(x or "")) for x in (r["company"], r["title"], r["status"], r["applied_on"], r["follow_up"], "; ".join(r["locations"]), "; ".join(r["terms"]), r["url"], r["notes"])])
    return Response(b.getvalue(), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=applications.csv"})


# ------------------------------------------------------------------- resumes
def _save_resume(name: str, kind: str, source: str, content: str, text: str) -> int:
    with db.connect() as c:
        old = c.execute("SELECT id FROM resumes WHERE name=?", (name,)).fetchone()
        vals = (name, kind, source, content, text, json.dumps(sorted(find_skills(text))), db.now())
        if old:
            c.execute("UPDATE resumes SET name=?,kind=?,source=?,content=?,text=?,skills=?,updated_at=? WHERE id=?", (*vals, old[0]))
            return old[0]
        return c.execute("INSERT INTO resumes(name,kind,source,content,text,skills,updated_at) VALUES(?,?,?,?,?,?,?)", vals).lastrowid


def _add_resume(filename: str, data: bytes, source: str = "") -> dict:
    try:
        text = importer.read_text(filename, data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    name = Path(filename).stem
    if filename.lower().endswith(".tex"):
        r = latex.parse(text)
        n = sum(not e.commented for e in r.entries)
        rid = _save_resume(name, "tex", source, text, latex.plain_text(text))
        return {"id": rid, "name": name, "tailorable": n > 0, "message": f"{n} entries and {sum(len(e.bullets) for e in r.entries if not e.commented)} bullets found." if n else "No bulleted entries were recognized, so this resume is used for matching only."}
    rid = _save_resume(name, "text", source, text, text)
    return {"id": rid, "name": name, "tailorable": False, "message": "Added for matching. Convert it to enable tailoring."}


@app.post("/api/resumes")
async def upload_resume(file: UploadFile):
    data = await file.read()
    if len(data) > 10_000_000:
        raise HTTPException(400, "That file is over 10 MB.")
    out = await asyncio.to_thread(_add_resume, file.filename or "resume.txt", data)
    await asyncio.to_thread(pipeline.rescore_all)
    return out


class PathIn(BaseModel):
    path: str


@app.post("/api/resumes/path")
def import_path(body: PathIn):
    """Read resumes from a local file or folder. The originals are never written to."""
    p = Path(body.path).expanduser()
    files = sorted(x for x in p.glob("*.tex") if " copy" not in x.name) if p.is_dir() else [p] if p.is_file() else []
    files = [x for x in files if x.suffix.lower() in (".tex", ".pdf", ".docx", ".txt", ".md")]
    if not files:
        raise HTTPException(400, "No resumes found there. Give a folder with .tex files, or one .tex, .pdf or .docx file.")
    out = [_add_resume(x.name, x.read_bytes(), str(x)) for x in files[:20]]
    pipeline.rescore_all()
    return out


@app.post("/api/resumes/{rid}/convert")
def convert_resume(rid: int):
    with db.connect() as c:
        r = c.execute("SELECT * FROM resumes WHERE id=?", (rid,)).fetchone()
    if not r:
        raise HTTPException(404, "Resume not found.")
    d, cost = claude(ai.import_resume, r["text"])
    tex = importer.to_tex(d)
    if texc.available():
        try:
            texc.compile_tex(tex)
        except texc.CompileError as e:
            raise HTTPException(500, str(e))
    _save_resume(r["name"], "tex", r["source"], tex, latex.plain_text(tex))
    return {"ok": True, "cost": cost}


@app.delete("/api/resumes/{rid}")
def delete_resume(rid: int):
    with db.connect() as c:
        c.execute("DELETE FROM resumes WHERE id=?", (rid,))
    pipeline.rescore_all()
    return {"ok": True}


def _sync_sources(c) -> None:
    """Pick up edits made to imported files since last time."""
    for r in c.execute("SELECT id,source,content,kind,updated_at FROM resumes WHERE source<>'' AND kind='tex'").fetchall():
        p = Path(r["source"])
        if p.suffix == ".tex" and p.is_file() and p.stat().st_mtime > r["updated_at"]:
            tex = p.read_text(encoding="utf-8", errors="replace")
            if tex != r["content"] and latex.parse(tex).entries:
                text = latex.plain_text(tex)
                c.execute("UPDATE resumes SET content=?,text=?,skills=?,updated_at=? WHERE id=?", (tex, text, json.dumps(sorted(find_skills(text))), db.now(), r["id"]))


def _load_bank(c):
    _sync_sources(c)
    rows = [dict(r) | {"skills": json.loads(r["skills"])} for r in c.execute("SELECT * FROM resumes WHERE kind='tex' ORDER BY id")]
    parsed = {r["id"]: latex.parse(r["content"]) for r in rows}
    rows = [r for r in rows if parsed[r["id"]].regions]
    if not rows:
        raise HTTPException(400, "Add a resume with bulleted entries first. You can do that in Settings.")
    return rows, parsed, bankmod.build([(r["name"], parsed[r["id"]]) for r in rows])


class TailorIn(BaseModel):
    resume_id: int | None = None
    note: str = ""


@app.post("/api/jobs/{job_id}/tailor")
def tailor_resume(job_id: int, body: TailorIn):
    with db.connect() as c:
        j = _job(c, job_id)
        rows, parsed, bank = _load_bank(c)
    rid = body.resume_id if body.resume_id in parsed else tailor.pick_base(rows, set(j["skills"]), j["categories"])
    name = next(r["name"] for r in rows if r["id"] == rid)
    base = parsed[rid]
    out, cost = claude(ai.tailor, j, pipeline.plain(j["description"])[:30000], bank, base, name, body.note)
    plan = tailor.check_plan(out.model_dump(), base, bank)
    used = {e["id"] for s in plan["sections"] for e in s["entries"]}
    content = {"base": rid, "base_name": name, "plan": plan, "summary": out.summary, "gaps": out.gaps, "cost": cost, "title_only": not j["description"],
               "original": [{"id": e.id, "title": e.title, "section": e.section, "bullets": [{"source": b.id, "text": b.text} for b in e.bullets]} for e in base.entries if not e.commented],
               "unused": [{"id": e.id, "title": e.title, "section": e.section, "bullets": [{"source": b.id, "original": b.text, "text": None, "relevance": 3, "reason": "", "blocked": "", "merged": []} for b in e.bullets]} for e in bank.entries.values() if e.id not in used]}
    with db.connect() as c:
        did = c.execute("INSERT INTO documents(job_id,kind,filename,created_at,content) VALUES(?,'resume','',?,?)", (job_id, db.now(), json.dumps(content))).lastrowid
    return content | {"document": did}


class PlanIn(BaseModel):
    document: int
    plan: dict


def _filename(c, j: dict, kind: str, company: str = "", role: str = "") -> str:
    p = db.profile(c)
    parts = [p["first_name"], p["last_name"], kind, company or j["company"], role or re.sub(r"\(.*?\)|\b(20\d\d|summer|fall|winter|spring)\b", "", j["title"], flags=re.I)]
    return "_".join(filter(None, (letters.safe(x) for x in parts)))


def _write(did: int, name: str, files: dict[str, bytes]) -> None:
    folder = config.DATA / "output" / str(did)
    folder.mkdir(parents=True, exist_ok=True)
    for ext, data in files.items():
        (folder / f"{name}.{ext}").write_bytes(data)


def _new_doc(c, old, content: dict, name: str) -> int:
    """Finished files are kept. A re-render of an already built document gets a new record."""
    if old["filename"]:
        return c.execute("INSERT INTO documents(job_id,kind,filename,created_at,content) VALUES(?,?,?,?,?)", (old["job_id"], old["kind"], name, db.now(), json.dumps(content))).lastrowid
    c.execute("UPDATE documents SET filename=?, content=?, created_at=? WHERE id=?", (name, json.dumps(content), db.now(), old["id"]))
    return old["id"]


def _doc(c, did: int, kind: str = ""):
    d = c.execute("SELECT * FROM documents WHERE id=?", (did,)).fetchone()
    if not d or kind and d["kind"] != kind:
        raise HTTPException(404, "Document not found.")
    return d


@app.post("/api/tailor/render")
def render_resume(body: PlanIn):
    with db.connect() as c:
        d = _doc(c, body.document, "resume")
        content = json.loads(d["content"])
        j = _job(c, d["job_id"])
        _, parsed, bank = _load_bank(c)
        name = _filename(c, j, "Resume")
    if content["base"] not in parsed:
        raise HTTPException(400, "The starting resume was removed. Tailor again.")
    base = parsed[content["base"]]
    plan = json.loads(json.dumps(body.plan))
    for s in plan["sections"]:       # rows the user switched off stay in the saved draft but not in the file
        for e in s["entries"]:
            e["bullets"] = [b for b in e["bullets"] if not b.get("off")]
        s["entries"] = [e for e in s["entries"] if e["bullets"] and not e.get("off")]
    if not any(s["entries"] for s in plan["sections"]):
        raise HTTPException(400, "Keep at least one entry.")
    try:
        if texc.available():
            pdf, tex, pages, dropped = tailor.fit_one_page(plan, base, bank)
        else:
            pdf, tex, pages, dropped = b"", tailor.render(plan, base, bank), 0, []
    except KeyError:
        raise HTTPException(409, "Your resume changed since this was drafted. Tailor again.")
    except (ValueError, texc.CompileError) as e:
        raise HTTPException(400, str(e))
    with db.connect() as c:
        did = _new_doc(c, d, content | {"plan": body.plan}, name)
    _write(did, name, {"tex": tex.encode()} | ({"pdf": pdf} if pdf else {}))
    return {"document": did, "filename": name, "pages": pages, "dropped": dropped, "pdf": bool(pdf)}


# ------------------------------------------------------------- cover letters
class Hint(BaseModel):
    note: str = ""


def _resume_text(c, j: dict) -> str:
    rows = [dict(r) | {"skills": json.loads(r["skills"])} for r in c.execute("SELECT * FROM resumes")]
    return next(r["text"] for r in rows if r["id"] == tailor.pick_base(rows, set(j["skills"]), j["categories"])) if rows else ""


@app.post("/api/jobs/{job_id}/letter")
def write_letter(job_id: int, body: Hint):
    with db.connect() as c:
        j, p = _job(c, job_id), db.profile(c)
        resume = _resume_text(c, j)
    out = claude(letters.draft, j, pipeline.plain(j["description"])[:30000], p, resume, body.note)
    with db.connect() as c:
        did = c.execute("INSERT INTO documents(job_id,kind,filename,created_at,content) VALUES(?,'letter','',?,?)", (job_id, db.now(), json.dumps(out))).lastrowid
    return out | {"document": did}


class RewriteIn(BaseModel):
    document: int
    slot: str
    values: dict[str, str]
    note: str = ""


@app.post("/api/letter/rewrite")
def rewrite_slot(body: RewriteIn):
    with db.connect() as c:
        d = _doc(c, body.document, "letter")
        j = _job(c, d["job_id"]); resume = _resume_text(c, j)
    content = json.loads(d["content"]) | {"values": body.values}
    if not any(s["id"] == body.slot and s["kind"] == "written" for s in content["slots"]):
        raise HTTPException(400, "That part of the letter can't be rewritten.")
    text, cost = claude(letters.rewrite, j, pipeline.plain(j["description"])[:30000], content, body.slot, body.note, resume)
    return {"text": text, "cost": cost}


class LetterIn(BaseModel):
    document: int
    values: dict[str, str]


@app.post("/api/letter/render")
def render_letter(body: LetterIn):
    with db.connect() as c:
        d = _doc(c, body.document, "letter")
        j = _job(c, d["job_id"])
        content = json.loads(d["content"]) | {"values": body.values}
        name = _filename(c, j, "CoverLetter", content.get("company", ""), content.get("role", ""))
    docx, pdf, msg = letters.fill(content), b"", ""
    try:
        pdf = letters.to_pdf(docx)
    except (RuntimeError, OSError) as e:
        msg = str(e)
    with db.connect() as c:
        did = _new_doc(c, d, content, name)
    _write(did, name, {"docx": docx} | ({"pdf": pdf} if pdf else {}))
    return {"document": did, "filename": name, "pdf": bool(pdf), "message": msg}


@app.post("/api/letter/template")
async def upload_template(file: UploadFile):
    try:
        return await asyncio.to_thread(letters.save_template, await file.read())
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(400, "Couldn't read that file. Save the template as a Word .docx.")


@app.get("/api/letter/template")
def get_template():
    return Response(letters.current_template()[0], media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document", headers={"Content-Disposition": "attachment; filename=cover-letter-template.docx"})


@app.get("/api/documents/{did}")
def get_document(did: int):
    with db.connect() as c:
        d = _doc(c, did)
    return dict(d) | json.loads(d["content"]) | {"document": did, "content": None}


@app.get("/api/documents/{did}/file.{ext}")
def document_file(did: int, ext: str, download: bool = False):
    with db.connect() as c:
        d = _doc(c, did)
    path = config.DATA / "output" / str(did) / f"{d['filename']}.{ext}"
    if ext not in ("pdf", "tex", "docx") or not d["filename"] or not path.is_file():
        raise HTTPException(404, "File not found.")
    return FileResponse(path, filename=path.name, content_disposition_type="attachment" if download or ext != "pdf" else "inline")


# ------------------------------------------------------------------- clipper
class Clip(BaseModel):
    url: str
    title: str
    company: str
    location: str = ""
    description: str = ""


@app.post("/api/clip")
def clip(b: Clip):
    u = urlparse(b.url)
    if u.scheme not in ("http", "https") or not b.title.strip() or not b.company.strip():
        raise HTTPException(400, "A web link, job title and company are needed.")
    r = RawJob(ref=canonical_url(b.url), company=b.company.strip()[:200], title=b.title.strip()[:300], url=b.url[:2000], locations=[x.strip() for x in b.location.split(";") if x.strip()], posted_at=None,
               description=pipeline.text_html(b.description))
    with db.connect() as c:
        s = pipeline.Store(c)
        job_id = s.upsert("clip", r, False)
        c.execute("UPDATE jobs SET active=1, hidden=0 WHERE id=?", (job_id,))
        c.execute("INSERT OR IGNORE INTO applications(job_id,status,updated_at) VALUES(?,'saved',?)", (job_id, db.now()))
    return {"id": job_id, "added": bool(s.new)}


@app.get("/clip")
def clip_page():
    return FileResponse(STATIC / "clip.html")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
