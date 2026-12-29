"""Parse a LaTeX resume into sections, entries and bullets, and rebuild it.

Untouched text keeps its original LaTeX exactly. Only bullets that were reworded
are regenerated, from plain text with **bold** marks.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

_SECTION = re.compile(r"^[ \t]*\\(?:section|cvsection)\*?\s*\{([^{}]*)\}.*$", re.M)
_BEGIN = re.compile(r"\\begin\{itemize\}(?:\[[^\]]*\])?|\\resumeItemListStart")
_END = re.compile(r"\\end\{itemize\}|\\resumeItemListEnd")
_SPACER = re.compile(r"\A(?:\s|\\vspace\*?\{[^{}]*\}|\\(?:small|med|big)skip\b|\\resumeSubHeadingListStart|\\par\b)+")
_SKILL = re.compile(r"^(?P<pre>[ \t]*(?:\\item\s*)?(?:\\small\s*)?\\text(?:sb|bf)\{(?P<label>[^{}]+?):?\s*\}\s*(?:\{\s*:?\s*|:\s*)?)(?P<items>[^\\{}\n]+(?:\\[&%#_][^\\{}\n]*)*)(?P<post>\}?\s*(?:\\\\(?:\[[^\]]*\])?)?[ \t]*)$", re.M)


@dataclass
class Bullet:
    id: str
    raw: str            # LaTeX inside the bullet
    text: str           # plain text with **bold**
    editable: bool      # False if it holds LaTeX we cannot safely regenerate
    commented: bool = False


@dataclass
class Entry:
    id: str
    section: str
    heading: str        # raw LaTeX before the list
    title: str          # readable heading
    bullets: list[Bullet]
    commented: bool = False
    wrap: tuple[str, str] = ("\\begin{itemize}", "\\end{itemize}")


@dataclass
class SkillLine:
    label: str
    items: list[str]


@dataclass
class Resume:
    tex: str
    entries: list[Entry] = field(default_factory=list)
    skills: list[SkillLine] = field(default_factory=list)
    regions: dict[str, tuple[int, int, str, int]] = field(default_factory=dict)  # section -> (start, end, separator, heading start)
    skill_spans: list[tuple[int, int]] = field(default_factory=list)


def _braced(s: str, i: int) -> int:
    """Index just past the group that opens at s[i] == '{'."""
    depth = 0
    while i < len(s):
        if s[i] == "\\":
            i += 2; continue
        depth += {"{": 1, "}": -1}.get(s[i], 0)
        i += 1
        if depth == 0:
            return i
    return len(s)


def to_text(raw: str) -> tuple[str, bool]:
    """LaTeX -> readable text. The flag is False when something was not understood."""
    s = re.sub(r"(?<!\\)%.*", "", raw)
    s = re.sub(r"\\text(?:bf|sb)\{((?:[^{}]|\\[{}])*)\}", r"**\1**", s)
    s = re.sub(r"\\href\{[^{}]*\}\{(?:\\underline\{([^{}]*)\}|([^{}]*))\}", lambda m: m[1] or m[2] or "", s)
    clean = "\\href" not in raw
    s = re.sub(r"\\(?:underline|emph|textit|textrm|small)\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\(?:hfill|quad|qquad|;|,|\\(?:\[[^\]]*\])?)|\\vspace\*?\{[^{}]*\}", " ", s)
    s = s.replace("~", " ").replace("---", "—").replace("--", "–").replace("$\\sim$", "~").replace("\\textasciitilde{}", "~").replace("\\textasciitilde", "~")
    s = re.sub(r"\\([%&#_$])", r"\1", s)
    s = s.replace("``", '"').replace("''", '"')
    if re.search(r"\\[a-zA-Z]+|[{}]|(?<!\d)\$(?!\d)", s):
        clean = False
    s = re.sub(r"\\[a-zA-Z]+\*?", " ", s).replace("{", "").replace("}", "")
    return " ".join(s.split()), clean


_ESC = {"&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}", "\\": r"\textbackslash{}",
        "–": "--", "—": "---", "’": "'", "‘": "`", "“": "``", "”": "''", "→": r"$\rightarrow$", "≥": r"$\geq$", "≤": r"$\leq$", "×": r"$\times$", "µ": r"\textmu{}", "μ": r"\textmu{}", "\u00a0": "~", "‑": "-", "<": r"\textless{}", ">": r"\textgreater{}"}


def escape(text: str) -> str:
    return "".join(_ESC.get(ch, ch) for ch in text)


def from_text(text: str) -> str:
    """Plain text with **bold** -> LaTeX. All special characters are escaped."""
    text = " ".join(text.split())
    parts = re.split(r"\*\*(.+?)\*\*", text)
    return "".join(rf"\textbf{{{escape(p)}}}" if i % 2 else escape(p) for i, p in enumerate(parts))


def norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w%+./#]+", " ", text.replace("**", "").lower()).split())


def _id(prefix: str, *parts: str) -> str:
    return prefix + hashlib.sha1("|".join(norm(p) for p in parts).encode()).hexdigest()[:8]


def _bullets(body: str, entry_key: str, commented: bool) -> list[Bullet]:
    raws, i = [], 0
    marks = list(re.finditer(r"\\resumeItem\s*(?=\{)|\\item\b(?!ize)", body))
    for n, m in enumerate(marks):
        if m[0].startswith("\\resumeItem"):
            i = m.end()
            raws.append(body[i + 1:_braced(body, i) - 1].strip())
        else:
            raws.append(body[m.end():marks[n + 1].start() if n + 1 < len(marks) else len(body)].strip())
    out = []
    for raw in raws:
        text, ok = to_text(raw)
        if text:
            out.append(Bullet(_id("b", entry_key, text), raw, text, ok, commented))
    return out


def _entry_title(heading: str) -> str:
    head = heading.split("\\hfill")[0]
    if m := re.search(r"\\resume(?:Subheading|ProjectHeading)\s*", heading):
        groups, i = [], m.end()
        while i < len(heading) and len(groups) < 4:
            if heading[i] != "{":
                if heading[i].isspace():
                    i += 1; continue
                break
            j = _braced(heading, i)
            groups.append(to_text(heading[i + 1:j - 1])[0]); i = j
        return " – ".join(g for g in (groups[0:1] + groups[2:3]) if g).replace("**", "")
    head = re.sub(r"\|?\s*\\href\{[^{}]*\}\{(?:[^{}]|\{[^{}]*\})*\}", "", head)
    return to_text(head)[0].replace("**", "").strip(" |–-")


def _parse_entries(text: str, section: str, commented: bool) -> list[tuple[Entry, int, int]]:
    out, pos = [], 0
    while m := _BEGIN.search(text, pos):
        e = _END.search(text, m.end())
        if not e:
            break
        head_start = pos + (s.end() if (s := _SPACER.match(text[pos:m.start()])) else 0)
        heading = text[head_start:m.start()].rstrip()
        if not commented:
            heading = "\n".join(l for l in heading.splitlines() if not l.lstrip().startswith("%")).strip()
        title = _entry_title(heading)
        if title:
            key = norm(title)
            bs = _bullets(text[m.end():e.start()], key, commented)
            if bs:
                out.append((Entry(_id("e", title), section, heading, title, bs, commented, (m[0], e[0])), head_start, e.end()))
        pos = e.end()
    return out


def parse(tex: str) -> Resume:
    start = m.end() if (m := re.search(r"\\begin\{document\}", tex)) else 0
    end = tex.rfind("\\end{document}")
    end = end if end > 0 else len(tex)
    res = Resume(tex)
    heads = [m for m in _SECTION.finditer(tex, start, end) if not tex[:m.end()].rsplit("\n", 1)[-1].lstrip().startswith("%")]
    for i, h in enumerate(heads):
        name = to_text(h[1])[0]
        a, b = h.end(), heads[i + 1].start() if i + 1 < len(heads) else end
        body = tex[a:b]
        # Same length, so offsets into the original stay valid.
        live = re.sub(r"(?m)^[ \t]*%.*$", lambda m: " " * len(m[0]), body)
        found = _parse_entries(live, name, False)
        if found:
            sep = body[found[0][2]:found[1][1]] if len(found) > 1 else "\n\n\\vspace{6pt}\n\n"
            sep = "\n".join(l for l in sep.splitlines(keepends=False) if not l.lstrip().startswith("%"))
            res.regions[name] = (a + found[0][1], a + found[-1][2], sep if sep.strip() or "\n" in sep else "\n\n", h.start())
            res.entries += [e for e, _, _ in found]
        # Commented-out entries stay available as material for other versions.
        for block in re.findall(r"(?:^[ \t]*%.*\n?)+", body, re.M):
            un = re.sub(r"(?m)^[ \t]*%[ ]?", "", block)
            res.entries += [e for e, _, _ in _parse_entries(un, name, True)]
        if not found and re.search(r"skill|technolog|competenc|tools", name, re.I):
            for m in _SKILL.finditer(live):
                items = [x.strip() for x in re.split(r",(?![^()]*\))", m["items"]) if x.strip()]
                res.skills.append(SkillLine(to_text(m["label"])[0], [to_text(x)[0] for x in items]))
                res.skill_spans.append((a + m.start("items"), a + m.end("items")))
    return res


def plain_text(tex: str) -> str:
    """All visible text, for skill matching."""
    r = parse(tex)
    lines = [f"{e.title}\n" + "\n".join(b.text for b in e.bullets) for e in r.entries if not e.commented]
    lines += [f"{s.label}: {', '.join(s.items)}" for s in r.skills]
    if not lines:
        body = tex.split("\\begin{document}")[-1]
        return to_text(body)[0]
    return "\n".join(lines).replace("**", "")


def render_entry(e: Entry, bullets: list[str]) -> str:
    """bullets are raw LaTeX."""
    if "resumeItem" in e.wrap[0]:
        items = "\n".join(f"    \\resumeItem{{{b}}}" for b in bullets)
    else:
        items = "\n".join(f"    \\item {b}" for b in bullets)
    return f"{e.heading}\n{e.wrap[0]}\n{items}\n{e.wrap[1]}"


def rebuild(base: Resume, sections: dict[str, list[tuple[Entry, list[str]]]], skills: list[list[str]] | None = None) -> str:
    """Replace each section's entries and the skill lists; leave everything else as is."""
    edits = []
    for name, (a, b, sep, head) in base.regions.items():
        if sections.get(name):
            edits.append((a, b, sep.join(render_entry(e, bs) for e, bs in sections[name])))
        elif name in sections:       # everything switched off, so drop the heading too
            edits.append((head, b, ""))
    if skills:
        for (a, b), items in zip(base.skill_spans, skills):
            tail = re.search(r"\s*$", base.tex[a:b])[0]
            edits.append((a, b, ", ".join(escape(x) for x in items) + tail))
    tex = base.tex
    for a, b, new in sorted(edits, reverse=True):
        tex = tex[:a] + new + tex[b:]
    return tex
