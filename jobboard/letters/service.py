"""Cover letters from the user's own .docx template."""
from __future__ import annotations

import io
import re
import shutil
import subprocess
import tempfile
import threading
from datetime import date
from pathlib import Path

from docx import Document
from docx.shared import Pt

from .. import ai, config, db
from . import template

_lock = threading.Lock()   # LibreOffice allows one instance per profile
TEMPLATE = lambda: config.DATA / "letters" / "template.docx"


def default_template() -> bytes:
    d = Document()
    d.styles["Normal"].font.name, d.styles["Normal"].font.size = "Calibri", Pt(11)
    for p in ("{{my_name}}", "{{date}}", "Dear {{hiring_manager}},",
              "I am applying for the {{role}} position at {{company}}. {{? One sentence on what specifically draws me to this company's work, based on something concrete}}",
              "{{? Two or three sentences connecting my most relevant project or experience to what this team does}}",
              "{{? One or two sentences on what I want to learn or contribute in this role}}",
              "Thank you for your time and consideration. I would welcome the chance to talk.", "Sincerely,", "{{my_name}}"):
        d.add_paragraph(p)
    b = io.BytesIO(); d.save(b)
    return b.getvalue()


def current_template() -> tuple[bytes, bool]:
    p = TEMPLATE()
    return (p.read_bytes(), True) if p.exists() else (default_template(), False)


def save_template(data: bytes) -> list[dict]:
    slots = template.extract_slots(template.load(data))
    if not slots:
        raise ValueError("No {{placeholders}} found in that document.")
    TEMPLATE().parent.mkdir(parents=True, exist_ok=True)
    TEMPLATE().write_bytes(data)
    return [s.to_dict() for s in slots]


def draft(job: dict, description: str, profile: dict, resume_text: str, hint: str = "") -> dict:
    data, _ = current_template()
    doc = template.load(data)
    slots = template.extract_slots(doc)
    first, last = profile["first_name"], profile["last_name"]
    known = {"date": f"{date.today():%B} {date.today().day}, {date.today().year}", "my_name": f"{first} {last}".strip(), "first_name": first, "last_name": last}
    known |= {template.normalize_key(a["label"]): a["value"] for a in profile["answers"] if a.get("label") and a.get("value")}
    ask = [s.id for s in slots if s.kind == "field" and s.id not in known]
    info, cost = ai.extract_fields(job, description, ask)
    fields = {f.name: f.value for f in info.fields} | {k: v for k, v in known.items()}
    values = {s.id: fields.get(s.id, "") for s in slots if s.kind == "field"}
    written = [s.to_dict() for s in slots if s.kind == "written"]
    brief = ""
    if written:
        key = "brief:" + job["company_key"]
        with db.connect() as con:
            cached = db.get_kv(con, key)
        if cached and db.now() - cached["at"] < 30 * 86400:
            brief = cached["text"]
        else:
            brief, c = ai.research(job, description); cost += c
            if brief:
                with db.connect() as con:
                    db.set_kv(con, key, {"at": db.now(), "text": brief})
        text, c = ai.write_slots(job, description, template.template_text(doc), written, values, brief, resume_text, hint); cost += c
        values |= text
    return {"slots": [s.to_dict() for s in slots], "values": values, "brief": brief, "cost": cost, "company": info.company_short, "role": info.role_short}


def rewrite(job: dict, description: str, content: dict, slot_id: str, hint: str, resume_text: str) -> tuple[str, float]:
    data, _ = current_template()
    slot = next(s for s in content["slots"] if s["id"] == slot_id and s["kind"] == "written")
    out, cost = ai.write_slots(job, description, template.template_text(template.load(data)), [slot], content["values"], content["brief"], resume_text, hint, content["values"].get(slot_id, ""))
    return out[slot_id], cost


def fill(content: dict) -> bytes:
    data, _ = current_template()
    slots = {s.id: s for s in template.extract_slots(template.load(data))}
    return template.fill_bytes(data, {slots[k].key: v for k, v in content["values"].items() if k in slots})


def to_pdf(docx: bytes) -> bytes:
    exe = shutil.which("soffice") or shutil.which("libreoffice")
    if not exe:
        raise RuntimeError("LibreOffice is not installed, so only the .docx is available.")
    with tempfile.TemporaryDirectory() as tmp, _lock:
        src = Path(tmp, "letter.docx"); src.write_bytes(docx)
        profile = (config.DATA / "lo_profile").resolve().as_uri()
        r = subprocess.run([exe, f"-env:UserInstallation={profile}", "--headless", "--convert-to", "pdf", "--outdir", tmp, str(src)], capture_output=True, text=True, timeout=120)
        out = Path(tmp, "letter.pdf")
        if not out.exists():
            raise RuntimeError(f"PDF conversion failed: {(r.stderr or r.stdout).strip()[:300]}")
        return out.read_bytes()


def safe(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", text or "").strip("_")[:60]
