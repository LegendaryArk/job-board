import json
import pytest
from fastapi.testclient import TestClient
from jobboard import ai, pipeline
from test_resume import TEX

H = {"host": "127.0.0.1:8770"}


@pytest.fixture
def web(store):
    from jobboard.app import app
    with TestClient(app, base_url="http://127.0.0.1:8770") as c: yield c


def clip(web, **k):
    return web.post("/api/clip", json={"url": "https://amd.com/j/1", "title": "Firmware Intern", "company": "AMD", "location": "Markham, ON", "description": "RTOS & C, <b>SPI</b>"} | k).json()


def test_guards(web):
    assert web.get("/api/state", headers={"host": "evil.com"}).status_code == 403
    assert web.post("/api/refresh", headers={"origin": "https://evil.com"}).status_code == 403
    assert web.put("/api/profile", json={}, headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert "script-src" not in web.get("/").headers["content-security-policy"] and web.get("/static/../app.py").status_code == 404
    assert web.post("/api/clip", json={"url": "javascript:alert(1)", "title": "a", "company": "b"}).status_code == 400


def test_clip_filter_track(web):
    a = clip(web)
    assert a["added"] and not clip(web)["added"]
    j = web.get(f"/api/jobs/{a['id']}").json()
    assert "&lt;b&gt;SPI" in j["description"] and j["application"]["status"] == "saved" and "RTOS" in j["skills"]
    clip(web, url="https://x.co/2", title="Finance Intern", company="Bank", location="Austin, TX", description="Excel")
    q = lambda s: [x["company"] for x in web.get("/api/jobs?" + s).json()["jobs"]]
    assert q("category=embedded") == ["AMD"] and q("country=US") == ["Bank"] and q("q=firmw") == ["AMD"] and q("status=saved&sort=company") == ["AMD", "Bank"] and q('q="%20OR%20(') == []
    assert q("place=markham") == ["AMD"] and q("source=clip&category=business") == ["Bank"] and q("posted=1&term=none") and q("size=unknown,large")
    web.put(f"/api/jobs/{a['id']}/application", json={"status": "applied", "notes": "=1+1", "applied_on": "2026-12-29"})
    assert "'=1+1" in web.get("/api/applications.csv").text and web.get("/api/applications").json()[0]["status"] == "applied"
    assert web.put(f"/api/jobs/{a['id']}/application", json={"status": "nope"}).status_code == 400
    web.put(f"/api/jobs/{a['id']}/hidden", json={"hidden": True}); assert q("") == ["Bank"]
    web.put("/api/companies/bank/hidden", json={"hidden": True}); assert q("") == []


def test_profile_rescores(web):
    a = clip(web)
    web.put("/api/profile", json={"categories": ["business"]}); low = web.get(f"/api/jobs/{a['id']}").json()["score"]
    web.put("/api/profile", json={"categories": ["embedded"]}); assert web.get(f"/api/jobs/{a['id']}").json()["score"] > low


def test_tailor_flow(web, tmp_path, monkeypatch):
    src = tmp_path / "mine.tex"; src.write_text(TEX)
    r = web.post("/api/resumes/path", json={"path": str(src)}).json(); assert r[0]["tailorable"]
    a = clip(web); seen = {}

    def fake(job, desc, bank, base, name, note):
        seen.update(desc=desc)
        e = next(e for e in bank.entries.values() if "Rocket" in e.title)
        return ai.Tailored(summary="s", gaps=["g"], skills=[], entries=[{"entry_id": e.id, "bullets": [{"source_ids": [e.bullets[0].id], "text": "Built a quantum STM32 driver, cutting CPU time by 99%", "relevance": 5, "reason": "r"}, {"source_ids": [e.bullets[1].id], "text": "Verified a flash mock with **19 unit tests**", "relevance": 4, "reason": "r"}]}]), 0.01
    monkeypatch.setattr(ai, "tailor", fake)
    d = web.post(f"/api/jobs/{a['id']}/tailor", json={}).json()
    b = d["plan"]["sections"][0]["entries"][0]["bullets"]
    assert "RTOS" in seen["desc"] and b[0]["blocked"] and b[1]["text"]
    d["plan"]["sections"][1]["entries"][0]["off"] = True
    out = web.post("/api/tailor/render", json={"document": d["document"], "plan": d["plan"]}).json()
    tex = web.get(f"/api/documents/{out['document']}/file.tex").text
    assert "Verified a flash mock" in tex and "99%" not in tex and "\\item Drove a rover" not in tex and "section*{Projects}" not in tex and src.read_text() == TEX
    web.put(f"/api/jobs/{a['id']}/application", json={"status": "applied"})
    again = web.post("/api/tailor/render", json={"document": out["document"], "plan": d["plan"]}).json()
    docs = {x["id"]: x["used"] for x in web.get(f"/api/jobs/{a['id']}").json()["documents"]}
    assert docs == {out["document"]: 1, again["document"]: 0}
    assert web.get(f"/api/documents/{out['document']}/file.db").status_code == 404


def test_letter_flow(web, monkeypatch):
    calls = []
    monkeypatch.setattr(ai, "extract_fields", lambda j, d, n: (ai.Extracted(company_short="AMD", role_short="Firmware Intern", fields=[{"name": "company", "value": "AMD"}, {"name": "role", "value": "Firmware Intern"}, {"name": "hiring_manager", "value": "Hiring Manager"}]), 0.01))
    monkeypatch.setattr(ai, "research", lambda j, d: (calls.append(1), ("brief", 0.02))[1])
    monkeypatch.setattr(ai, "write_slots", lambda j, d, t, s, *a, **k: ({x["id"]: "Sentence " + x["id"] for x in s}, 0.01))
    from jobboard.letters import service
    monkeypatch.setattr(service, "to_pdf", lambda b: (_ for _ in ()).throw(RuntimeError("no office")))
    web.put("/api/profile", json={"first_name": "Ada", "last_name": "L"})
    a = clip(web); d = web.post(f"/api/jobs/{a['id']}/letter", json={}).json(); web.post(f"/api/jobs/{a['id']}/letter", json={})
    assert d["values"]["my_name"] == "Ada L" and len(calls) == 1
    r = web.post("/api/letter/render", json={"document": d["document"], "values": d["values"]}).json()
    assert r["filename"] == "Ada_L_CoverLetter_AMD_Firmware_Intern" and not r["pdf"]
    import io; from docx import Document
    text = "\n".join(p.text for p in Document(io.BytesIO(web.get(f"/api/documents/{r['document']}/file.docx").content)).paragraphs)
    assert "Sentence w1" in text and "{{" not in text


def test_ai_errors_are_readable(web, monkeypatch):
    def boom(*a, **k): raise ai.AIError("Claude declined this request.")
    monkeypatch.setattr(ai, "extract_fields", boom)
    r = web.post(f"/api/jobs/{clip(web)['id']}/letter", json={})
    assert r.status_code == 502 and r.json()["detail"] == "Claude declined this request."


def test_home_facets_and_detail(web):
    a = clip(web); clip(web, url="https://x.co/2", title="Embedded Software Intern", company="Other", location="Toronto, ON", description="RTOS, SPI and C")
    clip(web, url="https://x.co/3", title="Finance Intern", company="Bank", location="Austin, TX", description="Excel")
    web.put("/api/profile", json={"categories": ["embedded"], "countries": ["CA"]})
    h = web.get("/api/home").json()
    assert h["counts"]["open"] == 3 and h["counts"]["yours"] == 2 and h["fields"] == {"embedded": 2} | ({"swe": 1} if "swe" in h["fields"] else {})
    f = web.get("/api/facets?category=embedded").json()
    assert f["category"]["business"] == 1 and f["country"] == {"CA": 2} and f["status"] == {"saved": 2}
    for key in ("category=embedded", "country=US", "size=unknown", "level=phd", "pay=true", "due=true"):       # each count equals the list it leads to
        k, v = key.split("="); got = web.get("/api/facets").json()[k]
        assert (got if isinstance(got, int) else got.get(v, 0)) == web.get(f"/api/jobs?{key}").json()["total"], key
    d = web.get(f"/api/jobs/{a['id']}").json()
    assert "similar" in d and d["same_company"] == []
    web.put(f"/api/jobs/{a['id']}/application", json={"status": "applied", "follow_up": "2020-01-01"})
    assert [x["company"] for x in web.get("/api/home").json()["follow_up"]] == ["AMD"]
