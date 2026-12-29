"""Bring in .tex, PDF, DOCX or text resumes."""
from __future__ import annotations

import io
from pathlib import Path

from docx import Document
from pypdf import PdfReader

from . import latex


def read_text(filename: str, data: bytes) -> str:
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages)
    elif ext == ".docx":
        d = Document(io.BytesIO(data))
        text = "\n".join([p.text for p in d.paragraphs] + [c.text for t in d.tables for r in t.rows for c in r.cells])
    elif ext in (".txt", ".md", ".tex"):
        text = data.decode("utf-8", errors="replace")
    else:
        raise ValueError("Use a .tex, .pdf, .docx, .txt or .md file.")
    if not text.strip():
        raise ValueError("No text found in that file. If it is a scan, export a text-based PDF instead.")
    return text


def to_tex(d) -> str:
    """Imported (from ai.import_resume) -> LaTeX in the bundled layout."""
    t = latex.from_text
    out = [rf"\centerline{{\huge \textbf{{{t(d.name)}}}}}", r"\begin{center}", r" \;|\; ".join(t(c) for c in d.contact), r"\end{center}"]
    if d.education:
        out += [r"\section*{Education}", " \\\\\n".join(t(x) for x in d.education)]
    for s in d.sections:
        out.append(rf"\section*{{{t(s.name)}}}")
        blocks = []
        for e in s.entries:
            head = rf"\textbf{{{t(e.heading)}}}" + (f" -- {t(e.organization)}" if e.organization else "") + (rf" \hfill {t(e.dates)}" if e.dates else "")
            if e.bullets:
                blocks.append(head + "\n\\begin{itemize}\n" + "\n".join(f"    \\item {t(b)}" for b in e.bullets) + "\n\\end{itemize}")
        out.append("\n\n\\vspace{6pt}\n".join(blocks))
    if d.skills:
        out += [r"\section*{Technical Skills}", " \\\\\n".join(rf"\textbf{{{t(s.label)}:}} {', '.join(t(i) for i in s.items)}" for s in d.skills)]
    layout = Path(__file__).with_name("imported.tex").read_text()
    return layout.replace("%%BODY%%", "\n".join(out))
