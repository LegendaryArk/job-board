from jobboard import pipeline
from jobboard.models import FetchResult, RawJob


def raw(ref="1", **k):
    return RawJob(**({"ref": ref, "company": "Acme", "title": "Firmware Intern", "url": f"https://acme.com/jobs/{ref}", "locations": ["Toronto, ON"]} | k))


def apply(db, *results):
    with db.connect() as c:
        s = pipeline.Store(c)
        for r in results: s.apply(r)


def rows(db, sql="SELECT * FROM jobs ORDER BY id"):
    with db.connect() as c: return [dict(r) for r in c.execute(sql)]


def test_same_url_merges(store):
    apply(store, FetchResult("feed", [raw(url="https://boards.greenhouse.io/acme/jobs/5")]), FetchResult("greenhouse:acme", [raw("5", url="https://acme.com/careers?gh_jid=5", title="Firmware Engineering Intern", description="<p>RTOS</p>")], direct=True))
    r = rows(store)
    assert len(r) == 1 and r[0]["title"] == "Firmware Engineering Intern" and "RTOS" in r[0]["skills"] and len(rows(store, "SELECT * FROM job_sources")) == 2


def test_fuzzy_merge_needs_place_and_term(store):
    apply(store, FetchResult("a", [raw(terms=["Summer 2027"])]), FetchResult("b", [raw("x", url="https://b.co/9", locations=["Toronto, Ontario, Canada"])]))
    assert len(rows(store)) == 1
    apply(store, FetchResult("c", [raw("y", url="https://c.co/1", locations=["Austin, TX"]), raw("z", url="https://c.co/2", terms=["Fall 2027"])]))
    assert len(rows(store)) == 3


def test_one_source_can_list_twins(store):
    apply(store, FetchResult("a", [raw("1"), raw("2")]))
    assert len(rows(store)) == 2


def test_closing(store):
    full, empty = FetchResult("feed", [raw()]), FetchResult("feed", [])
    apply(store, full, empty); assert rows(store)[0]["active"] == 1
    apply(store, empty); assert rows(store)[0]["active"] == 0
    apply(store, full); assert rows(store)[0]["active"] == 1
    apply(store, FetchResult("feed", [], complete=False), FetchResult("feed", [], complete=False), FetchResult("feed", [], not_modified=True)); assert rows(store)[0]["active"] == 1
    apply(store, FetchResult("feed", [raw(active=False)])); assert rows(store)[0]["active"] == 0


def test_company_board_outranks_feed(store):
    u = "https://jobs.lever.co/acme/8befaec7-bb9f-4cf3-a48c-46b5e3886bf3"
    apply(store, FetchResult("feed", [raw(url=u)]), FetchResult("lever:acme", [raw("L", url=u)], direct=True), FetchResult("lever:acme", [], direct=True), FetchResult("lever:acme", [], direct=True))
    assert rows(store)[0]["active"] == 0


def test_closed_postings_not_imported_and_html_cleaned(store):
    apply(store, FetchResult("feed", [raw(active=False), raw("2", description='<p onclick="x()">Hi<script>alert(1)</script><img src=x onerror=y><a href="javascript:z">l</a></p>')]))
    r = rows(store)
    assert len(r) == 1 and not any(x in r[0]["description"] for x in ("script", "onclick", "onerror", "alert"))
    assert pipeline.clean_html("## About\n\nText") == "<p>About</p><p>Text</p>"


def test_failed_source_does_not_stop_others(store, monkeypatch):
    import asyncio
    from jobboard import startups
    from jobboard.sources import boards, feeds, hn
    async def bad(*a, **k): raise RuntimeError("down")
    async def feed(f, x):
        if x["kind"] != "listings": raise RuntimeError("down")
        return FetchResult(x["name"], [raw(x["name"], title=f"{x['name']} Intern")])
    async def none(*a, **k): return 0
    for m, n, f in ((feeds, "fetch", feed), (boards, "fetch_amazon", bad), (hn, "fetch", bad), (startups, "refresh_yc", bad), (startups, "refresh_funding", bad), (startups, "discover_boards", none), (boards, "fetch_board", bad)):
        monkeypatch.setattr(m, n, f)
    assert pipeline.refresh()["error"] == ""
    assert len(rows(store)) == 2
    st = {r["name"]: r["ok"] for r in rows(store, "SELECT * FROM source_status")}
    assert st["simplify"] == 1 and st["amazon"] == 0


def test_board_limit_leaves_the_rest_for_later():
    from jobboard import pipeline
    due = [{"kind": "greenhouse", "slug": str(i)} for i in range(500)] + [{"kind": "lever", "slug": "x"}]
    keep, later = pipeline._capped(due)
    assert len(keep) == 451 and keep[0]["slug"] == "0" and keep[-1]["kind"] == "lever" and later["greenhouse"] == 50
