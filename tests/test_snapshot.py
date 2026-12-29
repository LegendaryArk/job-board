import asyncio
import json
from jobboard import linkcheck, pipeline, snapshot
from jobboard.models import FetchResult, RawJob
from test_pipeline import apply, raw, rows


def reset(db, tmp_path, monkeypatch, name):
    from jobboard import config
    d = tmp_path / name; monkeypatch.setattr(config, "DATA", d); db.init()


def build(db, at=1000):
    with db.connect() as c: db.set_kv(c, "last_refresh", at); db.set_kv(c, "history", [{"at": at, "open": 1, "new": 1, "closed": 0, "reopened": 0}])
    return snapshot.unpack(snapshot.pack(snapshot.build()))


def test_round_trip_keeps_facts_but_not_text(store, tmp_path, monkeypatch):
    apply(store, FetchResult("feed", [raw(), raw("2", title="Robotics Intern"), raw("3", title="Robotics Intern")]),
          FetchResult("lever:acme", [raw("L", url="https://jobs.lever.co/acme/8befaec7-bb9f-4cf3-a48c-46b5e3886bf3", description="<p>SECRETWORD RTOS and SPI in C. Must be a U.S. citizen.</p>")], direct=True), FetchResult("clip", [raw("mine", title="Clipped Intern")]))
    with store.connect() as c:
        store.set_kv(c, "profile", {"first_name": "Ada"}); c.execute("INSERT INTO applications VALUES(1,'applied','private note',NULL,NULL,1)"); c.execute("UPDATE jobs SET first_seen=5")
    data = build(store); text = json.dumps(data)
    assert not any(x in text for x in ("SECRETWORD", "Ada", "private note", "Clipped Intern"))
    before = rows(store)
    reset(store, tmp_path, monkeypatch, "b"); snapshot.apply(data); after = rows(store)
    assert len(after) == 3 and len(rows(store, "SELECT * FROM job_sources")) == 4
    a, b = next(x for x in before if x["auth"]), next(x for x in after if x["auth"])
    assert a["skills"] == b["skills"] and b["auth"] == "us_person" and b["description"] == "" and b["first_seen"] == 5 and json.loads(b["match"])["confidence"] == "full"
    assert build(store) == data                          # nothing is lost by restoring and saving again
    s = snapshot.apply(data); assert s.new == 0 and len(rows(store)) == 3


def test_snapshot_closes_and_keeps_personal_data(store, tmp_path, monkeypatch):
    apply(store, FetchResult("feed", [raw()])); opened = build(store, 1000)
    apply(store, FetchResult("feed", []), FetchResult("feed", [])); closed = build(store, 2000)
    assert rows(store)[0]["closed_at"]
    reset(store, tmp_path, monkeypatch, "b"); snapshot.apply(opened)
    with store.connect() as c: c.execute("INSERT INTO applications VALUES(1,'saved','note',NULL,NULL,1)"); c.execute("UPDATE jobs SET hidden=1")
    s = snapshot.apply(closed); r = rows(store)[0]
    assert s.closed == 1 and not r["active"] and r["hidden"] and rows(store, "SELECT * FROM applications")[0]["notes"] == "note"


def test_older_snapshot_does_not_undo_local_checks(store, tmp_path, monkeypatch):
    apply(store, FetchResult("feed", [raw()])); old = build(store, 1000)
    apply(store, FetchResult("feed", []), FetchResult("feed", []))
    with store.connect() as c: store.set_kv(c, "last_refresh", 5000)
    snapshot.apply(old); assert not rows(store)[0]["active"]


def test_collapse_is_not_published(store, tmp_path):
    import pytest
    build(store)
    with store.connect() as c: store.set_kv(c, "history", [{"at": 1, "open": 1000, "new": 0, "closed": 0, "reopened": 0}, {"at": 2, "open": 100, "new": 0, "closed": 900, "reopened": 0}])
    with pytest.raises(SystemExit): snapshot.write(tmp_path / "out", 0.6)
    assert not (tmp_path / "out").exists()
    snapshot.write(tmp_path / "out", 0.05); assert "100 open" in (tmp_path / "out/README.md").read_text()


class Fake:
    def __init__(self, codes): self.codes = codes
    async def get(self, url, **k):
        code = self.codes(url)
        if isinstance(code, Exception): raise code
        return type("R", (), {"status_code": code})()


def age(db):
    with db.connect() as c: c.execute("UPDATE jobs SET link_checked=link_checked-90000")


def test_dead_links_close_after_two_days(store):
    apply(store, FetchResult("feed", [raw(), raw("2", title="Other Intern"), raw("3", title="Third Intern")]))
    f = Fake(lambda u: 404 if u.endswith("/1") else TimeoutError() if u.endswith("/2") else 200)
    asyncio.run(linkcheck.run(f, 50)); assert all(r["active"] for r in rows(store))
    asyncio.run(linkcheck.run(f, 50)); assert all(r["active"] for r in rows(store))     # same day
    age(store); asyncio.run(linkcheck.run(f, 50)); assert [r["active"] for r in rows(store)] == [0, 1, 1]
    apply(store, FetchResult("feed", [raw(), raw("2", title="Other Intern"), raw("3", title="Third Intern")])); assert not rows(store)[0]["active"]


def test_site_that_refuses_everything_closes_nothing(store):
    apply(store, FetchResult("feed", [raw(str(i), title=f"Kind {i} Intern") for i in range(8)]))
    for _ in range(3): asyncio.run(linkcheck.run(Fake(lambda u: 404), 50)); age(store)
    assert all(r["active"] for r in rows(store))


def test_dead_board_hands_over_to_feeds(store):
    u = "https://jobs.lever.co/acme/8befaec7-bb9f-4cf3-a48c-46b5e3886bf3"
    apply(store, FetchResult("feed", [raw(url=u)]), FetchResult("lever:acme", [raw("L", url=u), raw("M", title="Only Here Intern")], direct=True))
    with store.connect() as c: s = pipeline.Store(c); s.drop_source("lever:acme")
    assert [r["active"] for r in rows(store)] == [1, 0] and s.closed == 1
