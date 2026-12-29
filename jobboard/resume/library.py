"""The resume builder's library: everything the user could put on a resume.

A section holds items (a job, a project, a school, a line of skills). An item has shared
details, such as dates, and one or more versions with their own bullets. A resume is a
layout: which sections, items, versions and bullets to use, and in what order.
"""
from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from . import latex
from .compile import compile_tex

KINDS = ("contact", "education", "entries", "skills", "text")
DEFAULT_SECTIONS = (("Contact", "contact"), ("Education", "education"), ("Experience", "entries"), ("Projects", "entries"), ("Technical Skills", "skills"))


def new_id() -> str:
    return uuid.uuid4().hex[:10]


class Part(BaseModel):
    id: str = Field("", max_length=40)

    @field_validator("id")
    @classmethod
    def fill(cls, v): return v or new_id()
    model_config = {"validate_default": True}


class Bullet(Part):
    text: str = Field(max_length=3000)
    right: str = Field("", max_length=200)      # education lines can have text on the right, such as a GPA


class Version(Part):
    name: str = Field("Main", max_length=80)
    title: str = Field("", max_length=300)      # replaces the item's title in this version
    org: str = Field("", max_length=300)        # the same, for the organization or degree
    bullets: list[Bullet] = Field([], max_length=60)


class Link(BaseModel):
    label: str = Field(max_length=200)
    url: str = Field("", max_length=1000)


class Item(BaseModel):
    title: str = Field("", max_length=300)      # role, project, school, skill label or contact text
    org: str = Field("", max_length=300)
    location: str = Field("", max_length=200)
    dates: str = Field("", max_length=200)
    url: str = Field("", max_length=1000)
    links: list[Link] = Field([], max_length=10)
    versions: list[Version] = Field(default_factory=lambda: [Version()], min_length=1, max_length=30)


class Pick(BaseModel):
    id: int
    on: bool = False
    version: str = ""
    off: list[str] = []         # bullets left out of this resume


class SectionPick(BaseModel):
    id: int
    on: bool = True
    items: list[Pick] = []


class Style(BaseModel):
    font: Literal["sans", "classic"] = "sans"
    size: Literal[10, 11, 12] = 11
    spacing: Literal["compact", "normal", "roomy"] = "normal"
    fit: bool = True            # tighten spacing and text size if it runs past one page


class Layout(BaseModel):
    sections: list[SectionPick] = []
    style: Style = Style()


def blank_layout(sections: list[dict]) -> Layout:
    """A new resume starts with the parts most resumes share."""
    return Layout(sections=[SectionPick(id=s["id"], items=[Pick(id=i["id"], on=s["kind"] in ("contact", "education", "skills")) for i in s["items"]]) for s in sections])


def resolve(layout: Layout, sections: list[dict]) -> Layout:
    """Match a saved layout to the current library: forget what was deleted, add what is new (switched off)."""
    by_id, out = {s["id"]: s for s in sections}, []
    for sp in [*layout.sections, *(SectionPick(id=s["id"]) for s in sections)]:
        s = by_id.pop(sp.id, None)
        if not s:
            continue
        items, picks = {i["id"]: i for i in s["items"]}, []
        for p in [*sp.items, *(Pick(id=i["id"]) for i in s["items"])]:
            i = items.pop(p.id, None)
            if i:
                ids = [v["id"] for v in i["versions"]]
                picks.append(p.model_copy(update={"version": p.version if p.version in ids else ids[0]}))
        out.append(sp.model_copy(update={"items": picks}))
    return Layout(sections=out, style=layout.style)


# -------------------------------------------------------------------- render
_SPACING = {"compact": (-4, 3, 4), "normal": (-3, 6, 6), "roomy": (0, 9, 8)}     # between bullets, between entries, around headings (pt)


def _preamble(st: Style) -> str:
    item, _, head = _SPACING[st.spacing]
    font = "\\usepackage[default]{sourcesanspro}\n" if st.font == "sans" else ""
    semibold = r"{\fontseries{sb}\selectfont #1}" if st.font == "sans" else r"\textbf{#1}"
    heading = r"\fontseries{sb}\selectfont" if st.font == "sans" else r"\bfseries"
    return rf"""\documentclass[{st.size}pt]{{article}}
\usepackage[letterpaper,margin=0.5in]{{geometry}}
{font}\usepackage[T1]{{fontenc}}
\usepackage[utf8]{{inputenc}}
\usepackage{{textcomp}}
\usepackage{{enumitem}}
\usepackage{{titlesec}}
\usepackage[hidelinks]{{hyperref}}
\raggedright
\pagestyle{{empty}}
\input{{glyphtounicode}}
\pdfgentounicode=1
\newcommand{{\textsb}}[1]{{{semibold}}}
\titleformat{{\section}}{{{heading}\large}}{{}}{{0pt}}{{}}[\vspace{{1pt}}\titlerule\vspace{{-2pt}}]
\titlespacing*{{\section}}{{0pt}}{{{head}pt}}{{{head}pt}}
\renewcommand\labelitemi{{$\vcenter{{\hbox{{\tiny$\bullet$}}}}$}}
\setlist[itemize]{{itemsep={item}pt, leftmargin=12pt, topsep=-1pt}}
"""


def web_link(url: str) -> str:
    """A link safe to place in \\href, or ''. Only web and mail links are allowed."""
    url = url.strip()
    if re.fullmatch(r"[^\s@/:]+@[^\s@/]+\.\w+", url):
        url = "mailto:" + url
    elif re.match(r"(?:[\w-]+\.)+[a-z]{2,}(?:[/?#]|$)", url, re.I):
        url = "https://" + url
    if not re.match(r"(?:https?://|mailto:)\S", url, re.I):
        return ""
    url = re.sub(r"[\\{}^\s\"<>`|]|[^\x00-\x7f]", lambda m: "".join(f"%{b:02X}" for b in m[0].encode()), url)
    return re.sub(r"[%#&]", lambda m: "\\" + m[0], url)


def _link(label: str, url: str, underline: bool = True) -> str:
    text, url = latex.from_text(label), web_link(url)
    if not url:
        return text
    return rf"\href{{{url}}}{{\underline{{{text}}}}}" if underline else rf"\href{{{url}}}{{{text}}}"


def _heading(i: dict, v: dict) -> str:
    t = latex.from_text
    title, place = v["title"] or i["title"], ", ".join(filter(None, (v["org"] or i["org"], i["location"])))
    left = (rf"\textsb{{{t(title)}}}" if title else "") + (f" -- {t(place)}" if place and title else t(place))
    left += "".join(f" | {_link(l['label'] or l['url'], l['url'])}" for l in i["links"] if l["label"] or l["url"])
    return left + (rf" \hfill {t(i['dates'])}" if i["dates"] else "")


def _version(i: dict, vid: str) -> dict:
    return next((v for v in i["versions"] if v["id"] == vid), i["versions"][0])


def _entry(i: dict, v: dict, bullets: list[dict]) -> str:
    # A line break before the list keeps the heading and its first bullet the same distance apart, with or without dates.
    rows = "\n".join(rf"    \item {latex.from_text(b['text'])}" for b in bullets)
    return _heading(i, v) + (" \\\\\n\\begin{itemize}\n" + rows + "\n\\end{itemize}" if rows else "")


def _section(s: dict, picks: list[Pick], gap: int, spare: bool) -> str:
    t, items, blocks = latex.from_text, {i["id"]: i for i in s["items"]}, []
    for p in picks:
        i = items[p.id]
        v = _version(i, p.version)
        bullets = [b for b in v["bullets"] if b["id"] not in p.off and b["text"].strip()]
        title = v["title"] or i["title"]
        if s["kind"] == "skills":
            words = ", ".join(t(b["text"]) for b in bullets)
            blocks.append((rf"\textsb{{{t(title)}:}} " if title else "") + words if words else "")
        elif s["kind"] == "text":
            blocks.append(" \\\\\n".join(t(b["text"]) for b in bullets))
        elif s["kind"] == "education":
            lines = [_heading(i, v)] + [rf"\hspace{{12pt}} {t(b['text'])}" + (rf" \hfill {t(b['right'])}" if b["right"] else "") for b in bullets]
            blocks.append(" \\\\[2pt]\n".join(x for x in lines if x))
        else:
            blocks.append(_entry(i, v, bullets))
    blocks = [b for b in blocks if b.strip()]
    if not blocks:
        return ""
    join = " \\\\[-1pt]\n" if s["kind"] == "skills" else f"\n\n\\vspace{{{gap}pt}}\n\n"
    out = f"\\section*{{{t(s['name'])}}}\n" + join.join(blocks)
    if spare and s["kind"] == "entries":
        out += "\n" + _spare(s, {p.id: p for p in picks})
    return out


def _spare(s: dict, used: dict[int, Pick]) -> str:
    """The rest of the library as comments. Tailoring reads those as material it may bring in."""
    out = []
    for i in s["items"]:
        chosen = _version(i, used[i["id"]].version if i["id"] in used else "")
        for v in i["versions"]:
            bullets = [b for b in v["bullets"] if b["text"].strip()]
            if bullets:
                out.append("\n".join("% " + l for l in _entry(i, chosen, bullets).splitlines()))
    return "\n\n" + "\n\n".join(out) if out else ""


def render(sections: list[dict], layout: Layout, style: Style | None = None, spare: bool = False) -> str:
    st = style or layout.style
    layout, by_id = resolve(layout, sections), {s["id"]: s for s in sections}
    head, body = [], []
    for sp in layout.sections:
        s, picks = by_id[sp.id], [p for p in sp.items if p.on]
        if not sp.on:
            continue
        if s["kind"] == "contact":
            if name := s["data"].get("name", "").strip():
                head.append(rf"\centerline{{\huge \textbf{{{latex.from_text(name)}}}}}" + "\n\\vspace{-6pt}")
            items = {i["id"]: i for i in s["items"]}
            row = [_link(items[p.id]["title"], items[p.id]["url"], "@" not in items[p.id]["title"]) for p in picks if items[p.id]["title"].strip()]
            if row:
                head.append("\\begin{center}\n" + " \\;|\\;\n".join(row) + "\n\\end{center}\n\\vspace{-9pt}")
        elif text := _section(s, picks, _SPACING[st.spacing][1], spare):
            body.append(text)
    if not head and not body:
        raise ValueError("Nothing is checked yet. Check a few items to build a resume.")
    return _preamble(st) + "\\begin{document}\n\n" + "\n\n".join(head + body) + "\n\n\\end{document}\n"


def build(sections: list[dict], layout: Layout) -> tuple[bytes, str, int, Style]:
    """-> (pdf, tex, pages, style used). With fit on, tighter styles are tried, but nothing is ever cut."""
    st = layout.style
    tries = [st]
    if st.fit:
        tighter = {"roomy": ["normal", "compact"], "normal": ["compact"], "compact": []}[st.spacing]
        tries += [st.model_copy(update={"spacing": s}) for s in tighter]
        tries += [st.model_copy(update={"spacing": "compact", "size": n}) for n in (11, 10) if n < st.size]
    first = None
    for style in tries:
        tex = render(sections, layout, style)
        pdf, pages = compile_tex(tex)
        first = first or (pdf, tex, pages, style)
        if pages <= 1:
            return pdf, tex, pages, style
    return first


# -------------------------------------------------------------------- import
_MONTH = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"
_DATES = re.compile(rf"\s*((?:(?:Incoming|Expected|Since),?\s+)?(?:{_MONTH}\s+)?(?:19|20)\d\d(?:\s*[-–—]\s*(?:Present|Current|Now|(?:{_MONTH}\s+)?(?:19|20)\d\d))?)$", re.I)
_HREF = re.compile(r"\\href\s*(?=\{)")
_BREAK = re.compile(r"\\\\(?:\[[^\]]*\])?")


def _take_links(raw: str) -> tuple[str, list[dict]]:
    """Cut \\href links out of LaTeX -> (what is left, links)."""
    links, out, pos = [], "", 0
    while m := _HREF.search(raw, pos):
        a = latex._braced(raw, m.end())
        gap = re.match(r"\s*", raw[a:])[0]
        b = latex._braced(raw, a + len(gap)) if raw[a + len(gap):a + len(gap) + 1] == "{" else a
        links.append({"label": latex.to_text(raw[a + len(gap) + 1:b - 1])[0], "url": _clean_url(raw[m.end() + 1:a - 1])})
        out += raw[pos:m.start()]
        pos = b
    return out + raw[pos:], links


def _clean_url(url: str) -> str:
    url = re.sub(r"\\([%#&_~])", r"\1", url.strip())
    return m[0] if (m := re.search(r"(?:https?://|mailto:).*", url)) else url      # drops stray text before the link


def split_heading(raw: str) -> dict:
    """The LaTeX above an entry's bullets -> title, org, location, dates, links."""
    out = {"title": "", "org": "", "location": "", "dates": "", "links": []}
    if m := re.search(r"\\resume(Subheading|ProjectHeading)\s*", raw):
        groups, i = [], m.end()
        while i < len(raw) and len(groups) < 4:
            if raw[i].isspace():
                i += 1; continue
            if raw[i] != "{":
                break
            j = latex._braced(raw, i)
            groups.append(raw[i + 1:j - 1]); i = j
        groups += [""] * (4 - len(groups))
        if m[1] == "Subheading":
            text = [latex.to_text(g)[0].replace("**", "") for g in groups]
            return out | {"title": text[0], "dates": text[1], "org": text[2], "location": text[3]}
        raw = groups[0] + (rf" \hfill {groups[1]}" if groups[1] else "")
    left, _, right = _BREAK.sub(" ", raw).partition("\\hfill")
    left, links = _take_links(left)
    bold = re.search(r"\\text(?:bf|sb)\s*(?=\{)", left)
    if bold:
        end = latex._braced(left, bold.end())
        title, rest = left[bold.end() + 1:end - 1], left[end:]
    else:
        title, _, rest = left.partition(" -- ")
    clean = lambda s: re.sub(r"(?:\s*\|\s*)+", " | ", latex.to_text(s.replace("$|$", "|"))[0].replace("**", "")).strip(" |–—-,")
    out |= {"title": clean(title), "org": clean(rest), "dates": clean(right), "links": links}
    if not out["dates"]:
        for k in ("org", "title"):
            if m := _DATES.search(out[k]):
                out |= {"dates": m[1], k: out[k][:m.start()].strip(" |–—-,")}
                break
    return out


def _kind_of(name: str) -> str:
    n = name.lower()
    if "education" in n: return "education"
    if re.search(r"skill|technolog|competenc|tools", n): return "skills"
    if re.search(r"summary|objective|profile|about|interests", n): return "text"
    return "entries"


def _contact(tex: str) -> tuple[str, list[dict]]:
    start = m.end() if (m := re.search(r"\\begin\{document\}", tex)) else 0
    head = tex[start:m.start()] if (m := latex._SECTION.search(tex, start)) else ""
    head = re.sub(r"(?m)(?<!\\)%.*$", "", head)
    # Give each piece its own slot, and keep links whole while splitting.
    slots: list[dict] = []

    def keep(m):
        _, links = _take_links(m[0])
        slots.append(links[0])
        return f" @@{len(slots) - 1}@@ "
    head = re.sub(r"\\href\s*\{[^{}]*\}\s*\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\}", keep, head)
    head = re.sub(r"\\vspace\*?\{[^{}]*\}|\\(?:begin|end)\{[^{}]*\}|\\centerline|\\\\(?:\[[^\]]*\])?|\n\s*\n|\$?\|\$?|\\(?:quad|qquad|textbar|cdot|bullet)\b\$?|•", "\x00", head)
    out = []
    for piece in head.split("\x00"):
        links = [slots[int(n)] for n in re.findall(r"@@(\d+)@@", piece)]
        text = latex.to_text(re.sub(r"@@\d+@@", "", piece))[0].replace("**", "").strip(" $;,")
        if text:
            out.append({"title": text, "url": text if web_link(text) else ""})
        out += [{"title": l["label"] or l["url"], "url": l["url"]} for l in links]
    name = out.pop(0)["title"] if out and not web_link(out[0]["title"]) and not re.search(r"\d", out[0]["title"]) else ""
    return name, out


def _education(body: str) -> list[dict]:
    items = []
    for line in _BREAK.split(re.sub(r"(?m)(?<!\\)%.*$", "", body)):
        line = re.sub(r"\\[hv]space\*?\{[^{}]*\}", " ", line).strip()
        if not line or not latex.to_text(line)[0]:
            continue
        left, _, right = line.partition("\\hfill")
        plain = latex.to_text(left)[0].replace("**", "")
        if not items or re.match(r"\\text(?:bf|sb)", left) or " -- " in left and _DATES.search(plain):
            items.append(split_heading(line) | {"bullets": []})
        else:
            items[-1]["bullets"].append({"text": latex.to_text(left)[0], "right": latex.to_text(right)[0].replace("**", "")})
    return items


def read(tex: str) -> dict:
    """A LaTeX resume -> {name, sections: [{name, kind, items: [{..., bullets, on}]}]} with commented-out entries off."""
    r = latex.parse(tex)
    name, contact = _contact(tex)
    out = [{"name": "Contact", "kind": "contact", "items": [c | {"bullets": [], "on": True} for c in contact]}]
    end = m.start() if (m := re.search(r"\\end\{document\}", tex)) else len(tex)
    heads = [m for m in latex._SECTION.finditer(tex, 0, end) if not m[0].lstrip().startswith("%")]
    for k, m in enumerate(heads):
        title = latex.to_text(m[1])[0]
        kind, items = _kind_of(title), []
        body = tex[m.end():heads[k + 1].start() if k + 1 < len(heads) else end]
        entries = [e for e in r.entries if e.section == title]
        if entries:
            kind = "education" if kind == "education" else "entries"
            seen = set()
            for e in sorted(entries, key=lambda e: e.commented):
                if (e.id, e.commented) in seen or (e.id, False) in seen and {b.id for b in e.bullets} <= {b.id for x in entries if x.id == e.id and not x.commented for b in x.bullets}:
                    continue
                seen.add((e.id, e.commented))
                items.append(split_heading(e.heading) | {"bullets": [{"text": b.text} for b in e.bullets], "on": not e.commented})
        elif kind == "skills":
            items = [{"title": s.label, "bullets": [{"text": x} for x in s.items], "on": True} for s in r.skills]
        elif kind == "education":
            items = [e | {"on": True} for e in _education(body)]
        else:
            lines = [latex.to_text(x)[0] for x in re.split(r"\n\s*\n|\\\\(?:\[[^\]]*\])?", re.sub(r"(?m)(?<!\\)%.*$", "", body))]
            kind, items = "text", [{"title": "", "bullets": [{"text": x} for x in lines if x], "on": True}] if any(lines) else []
        if items:
            out.append({"name": title, "kind": kind, "items": items})
    return {"name": name, "sections": out}


def _key(kind: str, i: dict) -> str:
    extra = "" if kind in ("contact", "skills", "text") else i.get("dates", "") if kind == "education" else i.get("org", "")
    return latex.norm(f"{i.get('title', '')} {extra}")


def same_bullets(a: list[dict], b: list[dict]) -> bool:
    f = lambda bs: [(latex.norm(x["text"]), latex.norm(x.get("right", ""))) for x in bs]
    return f(a) == f(b)


def short_names(names: list[str]) -> list[str]:
    """'noah_resume_embedded', 'noah_resume_software' -> 'Embedded', 'Software'"""
    words = [re.split(r"[\s_-]+", Path(n).stem.strip()) for n in names]
    n = 0
    while len(words) > 1 and all(len(w) > n + 1 for w in words) and len({w[n].lower() for w in words}) == 1:
        n += 1
    if n == 0 and len(words) == 1:       # nothing to compare with, so cut at the word "resume"
        low = [w.lower() for w in words[0]]
        n = low.index("resume") + 1 if "resume" in low[:-1] else 0
    out = [" ".join(w[n:]) for w in words]
    return [x[:1].upper() + x[1:] for x in out]


def merge(sections: list[dict], name: str, doc: dict, batch: list[str] = []) -> tuple[list[tuple[int, int, str]], int, int]:
    """Add an imported resume to the library, in place. New rows have id None, changed ones are marked dirty.

    batch: names of all resumes in this import. A version they share is named after each of them.
    -> (picks as (section index, item index, version id) in the resume's order, items added, versions added)
    """
    picks, added, versions = [], 0, 0
    for ds in doc["sections"]:
        want = _section_key(ds)
        n = next((n for n, s in enumerate(sections) if _section_key(s) == want), None)
        if n is None:
            sections.append({"id": None, "name": ds["name"], "kind": ds["kind"], "data": {}, "items": []})
            n = len(sections) - 1
        s = sections[n]
        if ds["kind"] == "contact" and doc["name"] and not s["data"].get("name"):
            s["data"]["name"] = doc["name"]; s["dirty"] = True
        for d in ds["items"]:
            key = _key(s["kind"], d)
            k = next((k for k, i in enumerate(s["items"]) if _key(s["kind"], i) == key), None)
            if k is None:
                s["items"].append(Item(**{x: d[x] for x in ("title", "org", "location", "dates", "url", "links") if x in d}, versions=[Version(name=name, bullets=d["bullets"])]).model_dump() | {"id": None})
                k = len(s["items"]) - 1
                added += 1
                v = s["items"][k]["versions"][0]
            else:
                i = s["items"][k]
                org = d.get("org", "") if latex.norm(d.get("org", "")) != latex.norm(i["org"]) else ""
                v = next((v for v in i["versions"] if same_bullets(v["bullets"], d["bullets"]) and latex.norm(v["org"]) == latex.norm(org)), None)
                if v is None:
                    v = Version(name=_free(name, i["versions"]), org=org, bullets=d["bullets"]).model_dump()
                    i["versions"].append(v); i["dirty"] = True
                    versions += 1
                else:
                    if name not in v["name"].split(", ") and set(v["name"].split(", ")) <= set(batch) and len(v["name"]) + len(name) < 78:
                        v["name"] += f", {name}"; i["dirty"] = True
                    # PDFs lose bold text and links. Take them from a LaTeX copy of the same words.
                    if not any("**" in b["text"] for b in v["bullets"]) and any("**" in b["text"] for b in d["bullets"]):
                        for old, new in zip(v["bullets"], d["bullets"]):
                            old["text"] = new["text"]
                        i["dirty"] = True
                if d.get("links") and not i["links"]:
                    i["links"] = d["links"]; i["dirty"] = True
            if d["on"]:
                picks.append((n, k, v["id"]))
    return picks, added, versions


def _section_key(s: dict) -> str:
    if s["kind"] in ("contact", "education", "skills"):
        return s["kind"]
    n = s["name"].lower()
    return "experience" if re.search(r"experience|employment|work", n) and not re.search(r"volunteer|leadership|research", n) else "projects" if "project" in n else latex.norm(n)


def _free(name: str, versions: list[dict]) -> str:
    have, n, out = {v["name"] for v in versions}, 2, name
    while out in have:
        out, n = f"{name} {n}", n + 1
    return out
