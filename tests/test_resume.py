import shutil
import pytest
from jobboard.resume import bank as B, compile as C, latex, tailor

TEX = r"""\documentclass{article}
\usepackage{enumitem}
\usepackage{hyperref}
\begin{document}
\section*{Education}
\textbf{State University} \hfill 2025
\section*{Experience}
\textbf{Firmware Developer} -- Rocket Club \hfill 2025 -- Present \\
\begin{itemize}
  \item Built an STM32 driver in C++ over SPI, cutting CPU time by \textbf{15\%} for 4 engineers
  \item Wrote \textbf{19 unit tests} with a flash mock
\end{itemize}

\vspace{6pt}

\textbf{Developer} -- App \& Co | \href{https://a.co/x_y}{\underline{GitHub}} \hfill 2024 \\
\begin{itemize}
  \item Shipped a Flutter app to 3500+ users
\end{itemize}
\section*{Projects}
\textbf{Rover}
\begin{itemize}
  \item Drove a rover using ROS2
\end{itemize}
% \textbf{Old Robot}
% \begin{itemize}
%   \item Tuned PID loops on 2 robots
% \end{itemize}
\section*{Technical Skills}
\textbf{Languages:} C++, Python, Dart \\
\textbf{Tools:} Git, Linux
\end{document}
"""
JAKE = r"""\begin{document}
\section{Experience}
  \resumeSubHeadingListStart
    \resumeSubheading{Analyst Intern}{May 2026}{Big Bank}{Toronto, ON}
      \resumeItemListStart
        \resumeItem{Built \textbf{3} models in Excel}
        \resumeItem{Cut costs 10\%}
      \resumeItemListEnd
  \resumeSubHeadingListEnd
\section{Technical Skills}
 \begin{itemize}[leftmargin=0.15in, label={}]
    \small{\item{
     \textbf{Languages}{: Python, SQL} \\
    }}
 \end{itemize}
\end{document}
"""


@pytest.fixture
def parsed():
    r = latex.parse(TEX)
    return r, B.build([("main", r)])


def entry(bank, name): return next(e for e in bank.entries.values() if name in e.title)


def propose(bank, name, *bullets, skills=()):
    e = entry(bank, name)
    return {"entries": [{"entry_id": e.id, "bullets": [{"source_ids": [e.bullets[i].id for i in ids], "text": t, "relevance": 3, "reason": ""} for ids, t in bullets]}], "skills": list(skills)}


def test_parse(parsed):
    r, bank = parsed
    assert [e.title for e in r.entries if not e.commented] == ["Firmware Developer – Rocket Club", "Developer – App & Co", "Rover"]
    assert entry(bank, "Old Robot").commented and r.entries[0].bullets[0].text.endswith("by **15%** for 4 engineers")
    assert [(s.label, s.items) for s in r.skills] == [("Languages", ["C++", "Python", "Dart"]), ("Tools", ["Git", "Linux"])]


def test_other_template():
    r = latex.parse(JAKE)
    e = r.entries[0]
    assert e.title == "Analyst Intern – Big Bank" and [b.text for b in e.bullets] == ["Built **3** models in Excel", "Cut costs 10%"]
    out = tailor.render(tailor.base_plan(r), r, B.build([("j", r)]))
    assert r"\resumeItem{Cut costs 10\%}" in out and out.count(r"\resumeSubHeadingListStart") == 1


def test_untouched_text_keeps_its_latex(parsed):
    r, bank = parsed
    out = tailor.render(tailor.base_plan(r), r, bank)
    assert r"\href{https://a.co/x_y}{\underline{GitHub}}" in out and r"\textbf{15\%}" in out and r"\textbf{State University} \hfill 2025" in out and latex.parse(out).entries[0].bullets[0].raw == r.entries[0].bullets[0].raw


def test_good_rewording_is_kept(parsed):
    r, bank = parsed
    p = tailor.check_plan(propose(bank, "Rocket", ([0], "Cut CPU time by **15%** with a C++ SPI driver on STM32")), r, bank)
    b = p["sections"][0]["entries"][0]["bullets"][0]
    assert b["text"] and not b["blocked"] and r"\textbf{15\%}" in tailor.render(p, r, bank)


@pytest.mark.parametrize("text", ["Built an STM32 driver, cutting CPU time by 45%", "Built an STM32 driver in Rust, cutting CPU time by 15%", "Built a CAN driver on STM32 in C++", "Led thousands of engineers on an STM32 driver", "Built an STM32 driver at Tesla", "Wrote FreeRTOS tasks on STM32"])
def test_invented_claims_are_rejected(parsed, text):
    r, bank = parsed
    b = tailor.check_plan(propose(bank, "Rocket", ([0], text)), r, bank)["sections"][0]["entries"][0]["bullets"][0]
    assert b["text"] is None and b["blocked"] and b["rejected"] == text


def test_claims_cannot_move_between_entries(parsed):
    r, bank = parsed
    bad = propose(bank, "Rover", ([0], "x"))
    bad["entries"][0]["bullets"][0]["source_ids"] = [entry(bank, "Rocket").bullets[0].id]
    p = tailor.check_plan(bad, r, bank)
    assert p["notes"] and all(b["text"] is None for s in p["sections"] for e in s["entries"] for b in e["bullets"])


def test_merge_must_cite_both(parsed):
    r, bank = parsed
    t = "Built an STM32 C++ SPI driver with **19 unit tests**, cutting CPU time by 15%"
    assert tailor.check_plan(propose(bank, "Rocket", ([0], t)), r, bank)["sections"][0]["entries"][0]["bullets"][0]["blocked"]
    ok = tailor.check_plan(propose(bank, "Rocket", ([0, 1], t)), r, bank)["sections"][0]["entries"][0]["bullets"][0]
    assert ok["text"] == t and len(ok["merged"]) == 1


def test_unknown_skills_dropped(parsed):
    r, bank = parsed
    p = tailor.check_plan(propose(bank, "Rocket", ([1], "Wrote **19 unit tests** with a flash mock"), skills=[{"label": "Languages", "items": ["Python", "Rust", "C++"]}]), r, bank)
    assert p["skills"][0]["items"] == ["Python", "C++"] and "Rust" in p["notes"][-1]
    assert r"\textbf{Languages:} Python, C++ \\" in tailor.render(p, r, bank)


def test_escaping():
    assert latex.from_text(r"50% of $5 & #1_a \input{/etc/passwd} **b~c**") == r"50\% of \$5 \& \#1\_a \textbackslash{}input\{/etc/passwd\} \textbf{b\textasciitilde{}c}"


@pytest.mark.skipif(not C.available(), reason="LaTeX not installed")
def test_compile_and_fit(parsed):
    r, bank = parsed
    p = tailor.base_plan(r)
    p["sections"][0]["entries"][0]["bullets"][0]["text"] = "Costs $5 & 50% of C# _x_ {y} ^ ~ \\ < > – “q” 1°"
    pdf, tex, pages, dropped = tailor.fit_one_page(p, r, bank)
    assert pdf[:4] == b"%PDF" and pages == 1 and not dropped
    with pytest.raises(C.CompileError): C.compile_tex(r"\documentclass{article}\begin{document}\nope\end{document}")


@pytest.mark.skipif(not C.available(), reason="LaTeX not installed")
def test_overflow_drops_least_relevant():
    many = "\n".join(rf"\item Bullet number {i} " + "word " * 60 for i in range(10))
    r = latex.parse(TEX.replace(r"\item Drove a rover using ROS2", many))
    bank = B.build([("m", r)]); p = tailor.base_plan(r)
    for i, b in enumerate(p["sections"][1]["entries"][0]["bullets"]): b["relevance"] = 1 if i == 3 else 5
    _, _, pages, dropped = tailor.fit_one_page(p, r, bank)
    assert pages == 1 and dropped[0].startswith("Bullet number 3 ")


def test_imported_resume_round_trip():
    from jobboard import ai
    from jobboard.resume import importer
    d = ai.Imported(name="A & B", contact=["a@b.co"], education=["School, 2027"], sections=[{"name": "Experience", "entries": [{"heading": "Analyst", "organization": "Bank", "dates": "2026", "bullets": ["Cut cost 10%"]}]}], skills=[{"label": "Skills", "items": ["Excel", "SQL"]}])
    tex = importer.to_tex(d); r = latex.parse(tex)
    assert r.entries[0].title == "Analyst – Bank" and r.skills[0].items == ["Excel", "SQL"]
    if C.available(): assert C.compile_tex(tex)[1] == 1
