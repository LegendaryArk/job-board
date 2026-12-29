"""Routes for the resume builder. The model and LaTeX live in resume/library.py."""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import config, db, pipeline
from .letters.service import safe
from .resume import compile as texc, latex, library as lib
from .skills import find_skills

router = APIRouter(prefix="/api/builder")
_import_lock = threading.Lock()


def _sections(c) -> list[dict]:
    out = [{"id": r["id"], "name": r["name"], "kind": r["kind"], "data": json.loads(r["data"]), "items": []} for r in c.execute("SELECT * FROM lib_sections WHERE deleted=0 ORDER BY id")]
    by_id = {s["id"]: s for s in out}
    for r in c.execute("SELECT * FROM lib_items WHERE deleted=0 ORDER BY id"):
        if r["section_id"] in by_id:
            by_id[r["section_id"]]["items"].append(json.loads(r["data"]) | {"id": r["id"]})
    return out


def _defaults(c) -> None:
    """First visit: the usual sections, with the name from the profile."""
    if not c.execute("SELECT 1 FROM lib_sections").fetchone():
        p = db.profile(c)
        for name, kind in lib.DEFAULT_SECTIONS:
            data = {"name": f"{p['first_name']} {p['last_name']}".strip()} if kind == "contact" else {}
            c.execute("INSERT INTO lib_sections(name,kind,data) VALUES(?,?,?)", (name, kind, json.dumps(data)))


def _row(c, table: str, rid: int, what: str):
    r = c.execute(f"SELECT * FROM {table} WHERE id=?", (rid,)).fetchone()
    if not r:
        raise HTTPException(404, f"{what} not found.")
    return r


def _folder(rid: int) -> Path:
    return config.DATA / "output" / f"builder-{rid}"


def _resumes(c, sections: list[dict]) -> list[dict]:
    used = {r[0] for r in c.execute("SELECT source FROM resumes WHERE source LIKE 'builder:%'")}
    return [{"id": r["id"], "name": r["name"], "updated_at": r["updated_at"], "used": f"builder:{r['id']}" in used,
             "layout": lib.resolve(lib.Layout.model_validate_json(r["layout"]), sections).model_dump()} for r in c.execute("SELECT * FROM built_resumes ORDER BY id")]


@router.get("")
def get_builder():
    with db.connect() as c:
        _defaults(c)
        s = _sections(c)
        return {"sections": s, "resumes": _resumes(c, s), "latex": texc.available(),
                "imports": [dict(r) for r in c.execute("SELECT id,name,kind,source FROM resumes WHERE source NOT LIKE 'builder:%' ORDER BY name")]}


# ----------------------------------------------------------------- library
class SectionIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: str = "entries"
    data: dict[str, str] = {}


@router.post("/sections")
def add_section(b: SectionIn):
    if b.kind not in lib.KINDS or not b.name.strip():
        raise HTTPException(400, "Give the section a name.")
    with db.connect() as c:
        rid = c.execute("INSERT INTO lib_sections(name,kind,data) VALUES(?,?,?)", (b.name.strip(), b.kind, json.dumps(b.data))).lastrowid
    return {"id": rid}


@router.put("/sections/{sid}")
def edit_section(sid: int, b: SectionIn):
    if not b.name.strip():
        raise HTTPException(400, "Give the section a name.")
    with db.connect() as c:
        _row(c, "lib_sections", sid, "Section")
        c.execute("UPDATE lib_sections SET name=?, data=? WHERE id=?", (b.name.strip(), json.dumps(b.data), sid))
    return {"ok": True}


class ItemIn(BaseModel):
    section_id: int
    data: lib.Item


@router.post("/items")
def add_item(b: ItemIn):
    with db.connect() as c:
        _row(c, "lib_sections", b.section_id, "Section")
        rid = c.execute("INSERT INTO lib_items(section_id,data) VALUES(?,?)", (b.section_id, b.data.model_dump_json())).lastrowid
    return b.data.model_dump() | {"id": rid}


@router.put("/items/{iid}")
def edit_item(iid: int, b: lib.Item):
    with db.connect() as c:
        _row(c, "lib_items", iid, "Item")
        c.execute("UPDATE lib_items SET data=? WHERE id=?", (b.model_dump_json(), iid))
    return b.model_dump() | {"id": iid}


class Deleted(BaseModel):
    deleted: bool


@router.put("/{what}/{rid}/deleted")
def set_deleted(what: str, rid: int, b: Deleted):
    """Deleting only hides the row, so it can be undone and resumes keep their choices."""
    table = {"items": "lib_items", "sections": "lib_sections"}.get(what)
    if not table:
        raise HTTPException(404, "Not found.")
    with db.connect() as c:
        _row(c, table, rid, "Item")
        c.execute(f"UPDATE {table} SET deleted=? WHERE id=?", (int(b.deleted), rid))
    return {"ok": True}


# ----------------------------------------------------------------- resumes
class ResumeIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    copy_of: int | None = None


class ResumeEdit(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=80)
    layout: lib.Layout | None = None


def _name(c, name: str, rid: int = 0) -> str:
    name = name.strip()
    if not name:
        raise HTTPException(400, "Give the resume a name.")
    if c.execute("SELECT 1 FROM built_resumes WHERE lower(name)=lower(?) AND id<>?", (name, rid)).fetchone():
        raise HTTPException(400, f'You already have a resume called "{name}".')
    return name


@router.post("/resumes")
def add_resume(b: ResumeIn):
    with db.connect() as c:
        name = _name(c, b.name)
        layout = _row(c, "built_resumes", b.copy_of, "Resume")["layout"] if b.copy_of else lib.blank_layout(_sections(c)).model_dump_json()
        return {"id": c.execute("INSERT INTO built_resumes(name,layout,updated_at) VALUES(?,?,?)", (name, layout, db.now())).lastrowid}


@router.put("/resumes/{rid}")
def edit_resume(rid: int, b: ResumeEdit):
    with db.connect() as c:
        r = _row(c, "built_resumes", rid, "Resume")
        name = _name(c, b.name, rid) if b.name is not None else r["name"]
        c.execute("UPDATE built_resumes SET name=?, layout=?, updated_at=? WHERE id=?", (name, b.layout.model_dump_json() if b.layout else r["layout"], db.now(), rid))
        c.execute("UPDATE resumes SET name=? WHERE source=?", (_shared_name(name), f"builder:{rid}"))
    return {"ok": True}


@router.delete("/resumes/{rid}")
def delete_resume(rid: int):
    with db.connect() as c:
        _row(c, "built_resumes", rid, "Resume")
        c.execute("DELETE FROM built_resumes WHERE id=?", (rid,))
        shared = c.execute("DELETE FROM resumes WHERE source=?", (f"builder:{rid}",)).rowcount
    if shared:
        pipeline.rescore_all()
    return {"ok": True}


def _shared_name(name: str) -> str:
    return f"{name} (builder)"


def _share(c, rid: int, name: str, sections: list[dict], layout: lib.Layout, style: lib.Style) -> bool:
    """Write this resume where matching and tailoring look. -> True if its skills changed, so scores are out of date"""
    tex = lib.render(sections, layout, style, spare=True)
    text = latex.plain_text(tex)
    skills = json.dumps(sorted(find_skills(text)))
    old = c.execute("SELECT id,content,skills FROM resumes WHERE source=?", (f"builder:{rid}",)).fetchone()
    if not old:
        c.execute("INSERT INTO resumes(name,kind,source,content,text,skills,updated_at) VALUES(?,'tex',?,?,?,?,?)", (_shared_name(name), f"builder:{rid}", tex, text, skills, db.now()))
    elif old["content"] != tex:
        c.execute("UPDATE resumes SET content=?,text=?,skills=?,updated_at=? WHERE id=?", (tex, text, skills, db.now(), old["id"]))
    return not old or old["skills"] != skills


class Use(BaseModel):
    on: bool


@router.put("/resumes/{rid}/use")
def use_resume(rid: int, b: Use):
    """Offer this resume to job matching and tailoring, or stop."""
    with db.connect() as c:
        r, sections = _row(c, "built_resumes", rid, "Resume"), _sections(c)
        if not b.on:
            c.execute("DELETE FROM resumes WHERE source=?", (f"builder:{rid}",))
    if b.on:
        layout = lib.Layout.model_validate_json(r["layout"])
        style = _built(sections, layout)[3]     # tailoring must start from the spacing that fits the page
        with db.connect() as c:
            _share(c, rid, r["name"], sections, layout, style)
    pipeline.rescore_all()
    return {"ok": True}


def _built(sections: list[dict], layout: lib.Layout) -> tuple[bytes, str, int, lib.Style]:
    try:
        return lib.build(sections, layout) if texc.available() else (b"", lib.render(sections, layout), 0, layout.style)
    except (ValueError, texc.CompileError) as e:
        raise HTTPException(400, str(e))


@router.post("/resumes/{rid}/build")
def build_resume(rid: int):
    with db.connect() as c:
        r = _row(c, "built_resumes", rid, "Resume")
        sections, layout = _sections(c), lib.Layout.model_validate_json(r["layout"])
        shared = c.execute("SELECT 1 FROM resumes WHERE source=?", (f"builder:{rid}",)).fetchone()
    pdf, tex, pages, style = _built(sections, layout)
    folder = _folder(rid)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "resume.tex").write_text(tex, encoding="utf-8")
    if pdf:
        (folder / "resume.pdf").write_bytes(pdf)
    if shared:
        with db.connect() as c:
            stale = _share(c, rid, r["name"], sections, layout, style)
        if stale:
            threading.Thread(target=pipeline.rescore_all, daemon=True).start()
    return {"pages": pages, "pdf": bool(pdf), "tightened": style != layout.style, "style": style.model_dump()}


@router.get("/resumes/{rid}/file.{ext}")
def resume_file(rid: int, ext: str, download: bool = False):
    with db.connect() as c:
        r, p = _row(c, "built_resumes", rid, "Resume"), db.profile(c)
    path = _folder(rid) / f"resume.{ext}"
    if ext not in ("pdf", "tex") or not path.is_file():
        raise HTTPException(404, "Build the resume first.")
    name = "_".join(filter(None, (safe(x) for x in (p["first_name"], p["last_name"], "Resume", r["name"]))))
    return FileResponse(path, filename=f"{name}.{ext}", content_disposition_type="attachment" if download or ext == "tex" else "inline")


# ------------------------------------------------------------------ import
class ImportIn(BaseModel):
    resumes: list[int] = []
    path: str = ""


@router.post("/import")
def import_resumes(b: ImportIn):
    """Fill the library from LaTeX resumes, and recreate each one as a layout. The files are only read."""
    docs = []
    with db.connect() as c:
        for rid in b.resumes:
            r = _row(c, "resumes", rid, "Resume")
            if r["kind"] != "tex":
                raise HTTPException(400, f"{r['name']} is not in LaTeX yet. Convert it first.")
            docs.append((r["name"], r["content"]))
    if b.path.strip():
        p = Path(b.path.strip()).expanduser()
        files = sorted(x for x in p.glob("*.tex") if " copy" not in x.name) if p.is_dir() else [p] if p.is_file() and p.suffix == ".tex" else []
        if not files:
            raise HTTPException(400, "No .tex files found there.")
        docs += [(x.stem, x.read_text(encoding="utf-8", errors="replace")) for x in files[:20]]
    if not docs:
        raise HTTPException(400, "Choose a resume to import.")
    names, items, versions, made, skipped = lib.short_names([n for n, _ in docs]), 0, 0, [], []
    with _import_lock, db.connect() as c:
        _defaults(c)
        sections, plans = _sections(c), []
        for name, (_, tex) in zip(names, docs):
            doc = lib.read(tex)
            if not any(s["kind"] in ("entries", "education", "skills") for s in doc["sections"]):
                skipped.append(name)
                continue
            picks, a, v = lib.merge(sections, name, doc, names)
            items, versions = items + a, versions + v
            plans.append((name, picks))
        for s in sections:
            if s["id"] is None:
                s["id"] = c.execute("INSERT INTO lib_sections(name,kind,data) VALUES(?,?,?)", (s["name"], s["kind"], json.dumps(s["data"]))).lastrowid
            elif s.get("dirty"):
                c.execute("UPDATE lib_sections SET data=? WHERE id=?", (json.dumps(s["data"]), s["id"]))
            for i in s["items"]:
                if len(i["versions"]) == 1 and set(i["versions"][0]["name"].split(", ")) <= set(names):
                    i["versions"][0]["name"] = "Main"; i["dirty"] = True
                data = lib.Item.model_validate({k: v for k, v in i.items() if k not in ("id", "dirty")}).model_dump_json()
                if i["id"] is None:
                    i["id"] = c.execute("INSERT INTO lib_items(section_id,data) VALUES(?,?)", (s["id"], data)).lastrowid
                elif i.get("dirty"):
                    c.execute("UPDATE lib_items SET data=? WHERE id=?", (data, i["id"]))
        for name, picks in plans:
            order = list(dict.fromkeys(n for n, _, _ in picks))
            layout = lib.Layout(sections=[lib.SectionPick(id=sections[n]["id"], items=[lib.Pick(id=sections[n]["items"][k]["id"], on=True, version=v) for m, k, v in picks if m == n]) for n in order])
            have = {r[0].lower() for r in c.execute("SELECT name FROM built_resumes")}
            free, n = name, 2
            while free.lower() in have:
                free, n = f"{name} {n}", n + 1
            made.append(c.execute("INSERT INTO built_resumes(name,layout,updated_at) VALUES(?,?,?)", (free, layout.model_dump_json(), db.now())).lastrowid)
    if not made:
        raise HTTPException(400, "No sections were recognized in " + ", ".join(skipped) + ".")
    return {"items": items, "versions": versions, "resumes": made, "skipped": skipped}
