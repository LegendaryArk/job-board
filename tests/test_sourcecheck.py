import asyncio
from datetime import date
import pytest
from jobboard import sourcecheck as sc
from jobboard.sources import registry
from test_pipeline import raw

NOW = 1_800_000_000
OK = {"open": 200, "new": 60, "companies": 50, "age": 1, "bad_links": 0, "own_site": 0.2}


def data(**k):
    return {"snapshot": "", **{s: [] for s in registry.SECTIONS}} | k


def feed(n): return {"name": n, "label": n.title(), "kind": "table", "url": f"https://raw.githubusercontent.com/{n}/list/main/README.md"}


def test_registry_file_is_valid_and_stable():
    d = registry.load()
    assert registry.dump(d) == registry.config.SOURCES.read_text()
    assert len({x["name"] for x in d["feeds"]}) == len(d["feeds"]) and all(x["kind"] in ("listings", "table", "companies") for x in d["feeds"])


@pytest.mark.parametrize("change,why", [({}, ""), ({"open": 10}, "only 10 open"), ({"age": 30}, "30 days old"), ({"age": None}, "dates"), ({"new": 3}, "only 3 postings"), ({"companies": 2}, "2 companies"), ({"bad_links": 50}, "unusable"), ({"own_site": 0.9}, "own site")])
def test_verdict(change, why):
    v = sc.verdict(OK | change)
    assert (v == "") if not why else why in v


def test_judge():
    q = sc.judge([raw("1", posted_at=NOW - 86400), raw("2", posted_at=NOW + 10**7), raw("3", url="http://localhost/x"), raw("4", active=False)], {"acme.com/jobs/1"}, NOW)
    assert q["open"] == 2 and q["age"] == 1 and q["bad_links"] == 1 and q["new"] == 1


def test_two_strikes_retire_and_success_clears(monkeypatch):
    good = [raw(str(i), posted_at=NOW) for i in range(3)]

    async def read(f, kind, url):
        if "bad" in url: raise ValueError("no table rows found")
        return good
    monkeypatch.setattr(sc, "_read", read)
    d = data(feeds=[feed("good") | {"strikes": 1}, feed("bad"), feed("other")])
    rep = []; asyncio.run(sc.check_existing(None, d, NOW, rep))
    assert [x.get("strikes") for x in d["feeds"]] == [None, 1, None] and "Warning for Bad" in rep[0]
    rep = []; asyncio.run(sc.check_existing(None, d, NOW + 3600, rep))
    assert len(d["feeds"]) == 3 and d["feeds"][1]["strikes"] == 1               # a second run the same day
    rep = []; asyncio.run(sc.check_existing(None, d, NOW + 7 * 86400, rep))
    assert [x["name"] for x in d["feeds"]] == ["good", "other"] and d["retired"][0]["name"] == "bad" and "strikes" not in d["retired"][0] and "Retired" in rep[0]


def test_outage_retires_nothing(monkeypatch):
    async def read(*a): raise OSError("network down")
    monkeypatch.setattr(sc, "_read", read)
    d = data(feeds=[feed(n) | {"strikes": 1} for n in "abc"]); rep = []
    asyncio.run(sc.check_existing(None, d, NOW, rep))
    assert len(d["feeds"]) == 3 and not d["retired"] and "network problem" in rep[0]


def test_search_adds_only_what_qualifies(monkeypatch):
    import time
    pushed = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - 3600))
    repo = lambda n, stars=500, **k: {"full_name": n, "html_url": "https://github.com/" + n, "default_branch": "main", "pushed_at": pushed, "fork": False, "stargazers_count": stars} | k
    items = [repo("new/list"), repo("copy/list"), repo("tiny/list", 3), repo("a-fork/list", fork=True), repo("have/list"), repo("Spam/List"), repo("old/list", pushed_at="2020-01-01T00:00:00Z")]

    class F:
        async def get(self, url, **k): return type("R", (), {"status_code": 200, "raise_for_status": lambda s: None, "json": lambda s: {"items": items}})()

    async def read(f, kind, url):
        if kind == "listings": raise ValueError
        return [raw(str(i), company=f"Co {i}", url=f"https://co{i}.com/jobs/1", posted_at=NOW) for i in range(100)]
    monkeypatch.setattr(sc, "_read", read)
    d = data(feeds=[feed("have")], ignored=["spam/list"]); rep = []
    asyncio.run(sc.find_feeds(F(), d, {"x"}, NOW, rep, date(2026, 12, 29)))
    assert [x["name"] for x in d["feeds"]] == ["have", "new"]                  # "copy" repeats the same postings
    assert any("Added [new/list]" in r for r in rep) and any("copy/list" in r and "only 0 postings" in r for r in rep)


def test_queries_follow_the_season():
    assert "summer 2027 internships" in sc.queries(date(2026, 12, 1)) and "summer 2027 internships" in sc.queries(date(2027, 3, 1)) and "summer 2028 internships" in sc.queries(date(2027, 8, 1))

@pytest.mark.parametrize("code,added", [(404, False), (200, True), (429, True)])
def test_lists_of_dead_links_are_not_added(monkeypatch, code, added):
    import time
    item = {"full_name": "new/list", "html_url": "https://github.com/new/list", "default_branch": "main", "fork": False, "stargazers_count": 500,
            "pushed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - 3600))}

    class F:
        async def get(self, url, **k): return type("R", (), {"status_code": code, "raise_for_status": lambda s: None, "json": lambda s: {"items": [item]}})()

    async def read(f, kind, url): return [raw(str(i), company=f"Co {i}", url=f"https://co{i}.com/jobs/1", posted_at=NOW) for i in range(100)]
    monkeypatch.setattr(sc, "_read", read)
    d = data(); rep = []
    asyncio.run(sc.find_feeds(F(), d, {"x"}, NOW, rep, date(2026, 12, 29)))
    assert bool(d["feeds"]) == added and (added or "100% of the links we sampled are dead" in rep[0])
