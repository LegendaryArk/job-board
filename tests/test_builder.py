import copy
import re
import pytest
from jobboard.resume import compile as C, latex, library as L
from test_app import web, clip     # noqa: F401
from test_resume import JAKE, TEX

VARIANT = TEX.replace("Wrote \\textbf{19 unit tests} with a flash mock", "Wrote tests for a web backend").replace("C++, Python, Dart", "Python, TypeScript")


def library(*docs):
    sections = []
    picks = [L.merge(sections, n, L.read(t), [n for n, _ in docs])[0] for n, t in docs]
    n = 0
    for s in sections:
        s["id"] = n = n + 1
        for i in s["items"]: i["id"] = n = n + 1
    layouts = [L.Layout(sections=[L.SectionPick(id=s["id"], items=[L.Pick(id=s["items"][k]["id"], on=True, version=v) for m, k, v in ps if m == j]) for j, s in enumerate(sections)]) for ps in picks]
    return sections, layouts


def test_import_merges_versions():
    s, _ = library(("Embedded", TEX), ("Software", VARIANT))
    exp = next(x for x in s if x["name"] == "Experience")
    fw, app = exp["items"]
    assert (fw["title"], fw["org"], fw["dates"]) == ("Firmware Developer", "Rocket Club", "2025 – Present") and [v["name"] for v in fw["versions"]] == ["Embedded", "Software"]
    assert app["links"] == [{"label": "GitHub", "url": "https://a.co/x_y"}] and [v["name"] for v in app["versions"]] == ["Embedded, Software"]
    assert next(x for x in s if x["kind"] == "skills")["items"][0]["title"] == "Languages"
    assert [i["title"] for x in s if x["name"] == "Projects" for i in x["items"]] == ["Rover", "Old Robot"]


def test_headings():
    j = L.read(JAKE)
    e = next(s for s in j["sections"] if s["name"] == "Experience")["items"][0]
    assert (e["title"], e["org"], e["location"], e["dates"]) == ("Analyst Intern", "Big Bank", "Toronto, ON", "May 2026")
    h = L.split_heading(r"\textbf{Dev} -- App \& Co September 2025 -- April 2030")          # text taken from a PDF has no \hfill
    assert (h["org"], h["dates"]) == ("App & Co", "September 2025 – April 2030")
    assert L.split_heading(r"\resumeProjectHeading{\textbf{Bot} $|$ \emph{C, ROS}}{2026}") | {"links": 0} == {"title": "Bot", "org": "C, ROS", "location": "", "dates": "2026", "links": 0}
    name, contact = L._contact("\\begin{document}\n\\begin{center}\\textbf{\\Huge Sam Lee} \\\\ 555-0100 $|$ \\href{mailto:s@x.co}{\\underline{s@x.co}} $|$ \\href{https://x.co/a\\%20b}{site}\\end{center}\n\\section{Education}")
    assert name == "Sam Lee" and [(c["title"], c["url"]) for c in contact] == [("555-0100", ""), ("s@x.co", "mailto:s@x.co"), ("site", "https://x.co/a%20b")]
    assert L.short_names(["sam_resume_embedded", "sam_resume_web dev"]) == ["Embedded", "Web dev"] and L.short_names(["cv"]) == ["Cv"]


def test_layout_controls_output():
    s, (a, b) = library(("Embedded", TEX), ("Software", VARIANT))
    assert "19 unit tests" in L.render(s, a) and "web backend" not in L.render(s, a) and "web backend" in L.render(s, b)
    exp = next(x for x in a.sections if len(x.items) == 2)
    fw = next(x for x in s if x["name"] == "Experience")["items"][0]
    exp.items[0].off = [fw["versions"][0]["bullets"][0]["id"]]
    exp.items.reverse()
    tex = L.render(s, a)
    assert "STM32" not in tex and tex.index("Flutter") < tex.index("19 unit tests")
    exp.on = False
    assert "section*{Experience}" not in L.render(s, a)
    with pytest.raises(ValueError): L.render(s, L.Layout())


def test_layout_survives_library_changes():
    s, (a, _) = library(("Embedded", TEX), ("Software", VARIANT))
    exp = next(x for x in s if x["name"] == "Experience")
    gone = exp["items"].pop(0)
    exp["items"].append(L.Item(title="New role").model_dump() | {"id": 999})
    r = next(x for x in L.resolve(a, s).sections if x.id == exp["id"])
    assert gone["id"] not in [p.id for p in r.items] and [p.on for p in r.items if p.id == 999] == [False]


def test_text_cannot_inject_latex():
    s = [{"id": 1, "name": "Work & \\input{x}", "kind": "entries", "data": {}, "items": [L.Item(title="\\write18{ls} 100%", links=[{"label": "a_b", "url": "https://x.co/}\\input{y}#z"}, {"label": "bad", "url": "javascript:alert(1)"}], versions=[L.Version(bullets=[L.Bullet(text="$x$ \\input{/etc/passwd}")])]).model_dump() | {"id": 2}]}]
    body = L.render(s, L.Layout(sections=[L.SectionPick(id=1, items=[L.Pick(id=2, on=True)])])).split("\\begin{document}")[1]
    assert not re.search(r"\\(input|write)", body) and "javascript" not in body and r"\href{https://x.co/\%7D\%5Cinput\%7By\%7D\#z}" in body


@pytest.mark.skipif(not C.available(), reason="needs LaTeX")
def test_build_fits_without_cutting():
    s, (a, _) = library(("Embedded", TEX), ("Software", VARIANT))
    assert L.build(s, a)[2] == 1
    v = next(x for x in s if x["name"] == "Projects")["items"][0]["versions"][0]
    v["bullets"] = [L.Bullet(text=f"Point {n}").model_dump() for n in range(42)]
    _, tex, pages, st = L.build(s, a)
    assert pages == 1 and st.spacing == "compact" and tex.count("Point ") == 42
    a.style.fit = False
    assert L.build(s, a)[2] == 2 and L.build(s, a)[3] == a.style


def test_builder_api(web, tmp_path, monkeypatch):
    for n, t in (("me_embedded", TEX), ("me_software", VARIANT)): (tmp_path / f"{n}.tex").write_text(t)
    assert [s["kind"] for s in web.get("/api/builder").json()["sections"]] == ["contact", "education", "entries", "entries", "skills"]
    r = web.post("/api/builder/import", json={"path": str(tmp_path)}).json()
    assert len(r["resumes"]) == 2 and (tmp_path / "me_embedded.tex").read_text() == TEX
    b = web.get("/api/builder").json()
    assert [x["name"] for x in b["resumes"]] == ["Embedded", "Software"] and len(b["sections"]) == 5
    again = web.post("/api/builder/import", json={"path": str(tmp_path)}).json()
    assert again["items"] == again["versions"] == 0                      # importing twice adds nothing to the library
    exp = b["sections"][2]; fw = exp["items"][0]; rid = r["resumes"][0]
    # Editing an item shows up in every resume that uses it, and choices are kept.
    data = {k: v for k, v in fw.items() if k != "id"}; data["dates"] = "2020"
    assert web.put(f"/api/builder/items/{fw['id']}", json=data).json()["versions"] == fw["versions"]
    layout = copy.deepcopy(b["resumes"][0]["layout"])
    next(p for s in layout["sections"] for p in s["items"] if p["id"] == fw["id"])["off"] = [fw["versions"][0]["bullets"][0]["id"]]
    web.put(f"/api/builder/resumes/{rid}", json={"layout": layout})
    out = web.post(f"/api/builder/resumes/{rid}/build").json()
    tex = web.get(f"/api/builder/resumes/{rid}/file.tex").text
    assert "2020" in tex and "STM32" not in tex and "Old Robot" not in tex and (out["pages"] == 1 or not C.available())
    # Sharing it makes it a base for tailoring, with the rest of the library as spare material.
    web.put(f"/api/builder/resumes/{rid}/use", json={"on": True})
    row = next(x for x in web.get("/api/state").json()["resumes"] if x["source"] == f"builder:{rid}")
    assert "STM32" not in row["skills"] and "C++" in row["skills"]
    from jobboard import app, db
    with db.connect() as c: rows, parsed, bank = app._load_bank(c)
    e = next(e for e in bank.entries.values() if "Firmware" in e.title)
    assert not e.commented and {x.text for x in e.bullets} >= {"Wrote tests for a web backend", "Wrote **19 unit tests** with a flash mock"} and any("Old Robot" in x.title and x.commented for x in bank.entries.values())
    # Delete and undo keep the resume's choices.
    web.put(f"/api/builder/items/{fw['id']}/deleted", json={"deleted": True})
    assert fw["id"] not in [i["id"] for s in web.get("/api/builder").json()["sections"] for i in s["items"]]
    web.put(f"/api/builder/items/{fw['id']}/deleted", json={"deleted": False})
    now = next(x for x in web.get("/api/builder").json()["resumes"] if x["id"] == rid)
    assert next(p for s in now["layout"]["sections"] for p in s["items"] if p["id"] == fw["id"])["off"]
    # Copies, names and errors
    assert web.post("/api/builder/resumes", json={"name": "embedded"}).status_code == 400
    assert web.post("/api/builder/resumes", json={"name": "Copy", "copy_of": rid}).status_code == 200
    assert web.put("/api/builder/resumes/9999", json={"name": "x"}).status_code == 404 and web.put("/api/builder/resumes/1/deleted", json={"deleted": True}).status_code == 404
    assert web.get(f"/api/builder/resumes/{rid}/file.db").status_code == 404 and web.post("/api/builder/import", json={"path": "/nope"}).status_code == 400
    web.delete(f"/api/builder/resumes/{rid}")
    assert not [x for x in web.get("/api/state").json()["resumes"] if x["source"].startswith("builder:")]
