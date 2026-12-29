"""Turn Claude's proposal into a checked, reviewable resume."""
from __future__ import annotations

import re

from ..skills import expand, find_skills
from . import latex
from .bank import Bank, entry_text
from .compile import compile_tex

_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
_WORDNUM = re.compile(r"\b(two|three|four|five|six|seven|eight|nine|ten|dozens?|hundreds?|thousands?|millions?|double[ds]?|tripled?|halved?)\b", re.I)
_NAME = re.compile(r"(?<![\w])(?:[A-Z][\w+#.]*[A-Z0-9+#][\w+#]*|[a-z]+[A-Z]\w*|[A-Z][a-z]+)(?![\w])")


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUM.findall(text)}


def problems(new: str, sources: str, entry: str) -> list[str]:
    """Claims in `new` the user never made. sources: cited bullets; entry: all text about that entry."""
    out = []
    if extra := _numbers(new) - _numbers(sources):
        out.append("number not in the original bullet: " + ", ".join(sorted(extra)))
    if extra := {w.lower() for w in _WORDNUM.findall(new)} - {w.lower() for w in _WORDNUM.findall(sources)}:
        out.append("quantity not in the original bullet: " + ", ".join(sorted(extra)))
    if extra := find_skills(new) - expand(find_skills(entry)):
        out.append("skill not in this entry: " + ", ".join(sorted(extra)))
    known = entry.lower()
    names = {m[0] for m in _NAME.finditer(new.replace("**", "")) if m.start() > 0}   # skip the opening verb
    if extra := {n for n in names if n.lower().rstrip(".") not in known}:
        out.append("name not in this entry: " + ", ".join(sorted(extra)))
    return out


def pick_base(resumes: list[dict], job_skills: set[str], categories: list[str]) -> int:
    """Closest version by skill overlap, with a nudge when its name matches the job's field."""
    words = {"embedded": "embedded firmware", "robotics": "robotics robot controls", "hardware": "hardware electrical mechanical", "swe": "software swe developer",
             "ai": "ai ml data", "business": "business finance marketing", "product": "product design", "quant": "quant trading"}

    def value(r):
        have = expand(set(r["skills"]))
        overlap = len(job_skills & have) / max(1, len(job_skills))
        name = r["name"].lower()
        hit = [i for i, c in enumerate(categories) if any(w in name for w in words.get(c, "").split())]
        return overlap + (0.35 - 0.1 * hit[0] if hit else 0)
    return max(resumes, key=value)["id"]


def base_plan(base: latex.Resume) -> dict:
    return {"sections": [{"name": s, "entries": [{"id": e.id, "bullets": [{"source": b.id, "text": None} for b in e.bullets]}
                                                 for e in base.entries if e.section == s and not e.commented]} for s in base.regions],
            "skills": [list(l.items) for l in base.skills]}


def check_plan(proposal: dict, base: latex.Resume, bank: Bank) -> dict:
    """Validate the proposal. Unsupported rewording reverts to the user's own bullet, with a note.

    proposal: {entries:[{entry_id, bullets:[{source_ids, text, relevance, reason}]}], skills:[{label, items}], ...}
    """
    notes, sections = [], {s: [] for s in base.regions}
    by_kind = {_kind(s): s for s in reversed(list(base.regions))}
    used, seen_entries = set(), set()
    for pe in proposal["entries"]:
        e = bank.entries.get(pe["entry_id"])
        if not e or e.id in seen_entries:
            continue
        section = e.section if e.section in sections else by_kind.get(_kind(e.section))
        if not section:
            continue
        seen_entries.add(e.id)
        bullets = []
        for pb in pe["bullets"]:
            ids = [i for i in pb["source_ids"] if i in bank.bullets and bank.bullets[i][1] == e.id and i not in used]
            if not ids:
                notes.append(f"Skipped a bullet for {e.title} that did not come from your resumes.")
                continue
            src = bank.bullets[ids[0]][0]
            text = " ".join(pb["text"].split())
            row = {"source": src.id, "original": src.text, "text": None, "reason": pb.get("reason", ""), "relevance": pb.get("relevance", 3), "blocked": "", "merged": []}
            used.add(src.id)
            if latex.norm(text) != latex.norm(src.text) and text:
                cited = "\n".join(bank.bullets[i][0].text for i in ids)
                bad = [] if all(bank.bullets[i][0].editable for i in ids) else ["contains formatting that can't be edited safely"]
                bad += problems(text, cited, entry_text(bank, e.id))
                if bad:
                    row["blocked"] = f"Kept your wording. The suggestion was rejected: {'; '.join(bad)}."
                    row["rejected"] = text
                else:
                    row["text"] = text
                    row["merged"] = [bank.bullets[i][0].text for i in ids[1:]]
                    used.update(ids)
            bullets.append(row)
        if bullets:
            sections[section].append({"id": e.id, "title": e.title, "commented": e.commented, "bullets": bullets})
    # A section Claude left empty would leave a bare heading, so keep the user's own entries there.
    for s in sections:
        if not sections[s]:
            sections[s] = [{"id": e.id, "title": e.title, "commented": False,
                            "bullets": [{"source": b.id, "original": b.text, "text": None, "reason": "", "relevance": 3, "blocked": "", "merged": []} for b in e.bullets]}
                           for e in base.entries if e.section == s and not e.commented]
    skills = []
    offered = {latex.norm(s["label"]): s["items"] for s in proposal.get("skills", [])}
    for line in base.skills:
        items, dropped = [], []
        for x in offered.get(latex.norm(line.label), line.items):
            real = bank.skill_items.get(x.strip().lower())
            (items if real else dropped).append(real or x)
        if dropped:
            notes.append(f"Left out of {line.label}, because no resume lists it: {', '.join(dropped)}.")
        skills.append({"label": line.label, "items": list(dict.fromkeys(items)) or line.items, "original": line.items})
    return {"sections": [{"name": n, "entries": es} for n, es in sections.items()], "skills": skills, "notes": notes}


def _kind(section: str) -> str:
    s = section.lower()
    for k in ("project", "experience", "leadership", "education", "volunteer", "award"):
        if k in s:
            return k
    return "experience" if "work" in s or "employment" in s else s


def render(plan: dict, base: latex.Resume, bank: Bank) -> str:
    """plan: {sections:[{name, entries:[{id, bullets:[{source, text|None}]}]}], skills:[{items}|list]}"""
    sections = {}
    for s in plan["sections"]:
        rows = []
        for pe in s["entries"]:
            e = bank.entries[pe["id"]]
            raws = []
            for b in pe["bullets"]:
                src, owner = bank.bullets[b["source"]]
                if owner != e.id:
                    raise ValueError("a bullet was attached to the wrong entry")
                raws.append(latex.from_text(b["text"]) if b.get("text") else src.raw)
            if raws:
                rows.append((e, raws))
        sections[s["name"]] = rows
    skills = [x["items"] if isinstance(x, dict) else x for x in plan.get("skills") or []]
    return latex.rebuild(base, sections, skills if len(skills) == len(base.skill_spans) else None)


def fit_one_page(plan: dict, base: latex.Resume, bank: Bank, tries: int = 12) -> tuple[bytes, str, int, list[str]]:
    """Compile; while over one page, drop the least relevant bullet. -> (pdf, tex, pages, dropped)"""
    dropped = []
    for _ in range(tries):
        tex = render(plan, base, bank)
        pdf, pages = compile_tex(tex)
        if pages <= 1:
            break
        rows = [(b.get("relevance", 3), -k, i, j, k) for i, s in enumerate(plan["sections"]) for j, e in enumerate(s["entries"])
                for k, b in enumerate(e["bullets"]) if len(e["bullets"]) > 1]
        if rows:
            _, _, i, j, k = min(rows)
            b = plan["sections"][i]["entries"][j]["bullets"].pop(k)
            dropped.append(b.get("text") or bank.bullets[b["source"]][0].text)
        else:
            multi = [(max(b.get("relevance", 3) for b in e["bullets"]), -j, i, j) for i, s in enumerate(plan["sections"]) for j, e in enumerate(s["entries"]) if len(s["entries"]) > 1]
            if not multi:
                break
            _, _, i, j = min(multi)
            dropped.append(bank.entries[plan["sections"][i]["entries"].pop(j)["id"]].title)
    return pdf, tex, pages, dropped
