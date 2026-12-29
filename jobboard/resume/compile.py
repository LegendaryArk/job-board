"""Compile LaTeX in a throwaway folder, with shell access off."""
from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from pypdf import PdfReader


class CompileError(RuntimeError):
    pass


def available() -> bool:
    return bool(shutil.which("latexmk") and shutil.which("pdflatex"))


def compile_tex(tex: str) -> tuple[bytes, int]:
    """-> (pdf bytes, page count)"""
    if not available():
        raise CompileError("LaTeX is not installed. Run `jobboard doctor` for the install command, or download the .tex file.")
    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "resume.tex").write_text(tex, encoding="utf-8")
        env = os.environ | {"openin_any": "p", "openout_any": "p", "shell_escape": "f"}
        try:
            p = subprocess.run(["latexmk", "-norc", "-pdf", "-interaction=nonstopmode", "-halt-on-error", "-latexoption=-no-shell-escape", "resume.tex"],
                               cwd=tmp, env=env, capture_output=True, text=True, errors="replace", timeout=90, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise CompileError("LaTeX took longer than 90 seconds.")
        out = Path(tmp, "resume.pdf")
        if p.returncode or not out.exists():
            log = Path(tmp, "resume.log")
            text = log.read_text(errors="replace") if log.exists() else p.stdout
            err = re.search(r"^! .*(?:\n.*){0,3}", text, re.M)
            raise CompileError("LaTeX could not build this resume: " + (err[0] if err else p.stdout[-400:]).strip())
        pdf = out.read_bytes()
    return pdf, len(PdfReader(io.BytesIO(pdf)).pages)
