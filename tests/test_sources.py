from datetime import datetime, timezone
from jobboard import browser, startups
from jobboard.details import find_jobposting
from jobboard.http import is_public_url
from jobboard.sources import boards, feeds, hn


def test_listings():
    jobs = feeds.parse_listings("x", [{"id": "1", "company_name": "Tesla", "title": "Firmware Intern", "url": "https://www.tesla.com/careers/search/job/275494", "locations": ["Palo Alto, CA"], "terms": ["Summer 2027"], "active": True, "is_visible": True, "date_posted": 5},
                                      {"id": "2", "company_name": "B", "title": "T", "url": "https://b.co", "active": False, "terms": ["N/A"]}])
    assert jobs[0].active and jobs[0].terms == ["Summer 2027"] and not jobs[1].active and jobs[1].terms == []


def test_tables():
    md = """| Company | Role | Location | Apply | Date Posted |
|--------|------|----------|:-----:|------|
| Autodesk | Developer Intern (Summer 2027) | Toronto, ON | [![Apply](https://img.shields.io/badge/x)](https://a.co/1) | Dec 25, 2026 |
| ↳ | PM Intern | Montreal, QC | [![Apply](https://img.shields.io/badge/x)](https://a.co/2) | Dec 25, 2026 |

| Company | Position | Location | Salary | Posting | Age |
|---|---|---|---|---|---|
| <a href="https://www.uber.com"><strong>Uber</strong></a> | SWE Intern | San Francisco, CA +2 | $67/hr | <a href="https://u.co/3"><img src="https://i.imgur.com/J.png" alt="Apply"/></a> | 9d |
"""
    j = feeds.parse_tables(md, datetime(2026, 12, 29, tzinfo=timezone.utc))
    assert [(x.company, x.url) for x in j] == [("Autodesk", "https://a.co/1"), ("Autodesk", "https://a.co/2"), ("Uber", "https://u.co/3")]
    assert j[2].locations == ["San Francisco, CA"] and j[2].salary == "$67/hr" and datetime.fromtimestamp(j[2].posted_at, timezone.utc).day == 20


def test_other_table_formats():
    now = datetime(2026, 12, 29, tzinfo=timezone.utc)
    a = feeds.parse_tables("""| Company | Role | Location | Posted | Visa | **Apply** |
|--|--|--|--|--|--|
| **OCLC** | Software Intern \U0001F6C2 | Dublin, OH | 1w | ok | [<img src="images/apply.png" alt="Apply">](https://o.co/1) |

| Company | Role | Location | Age |
|--|--|--|--|
| Intel | [AI Intern (PhD) \u00b7 $38 \u2013 $94/hr](https://intel.co/2) | Phoenix, AZ | 0d |""", now)
    assert [(x.title, x.url) for x in a] == [("Software Intern", "https://o.co/1"), ("AI Intern (PhD)", "https://intel.co/2")]
    assert datetime.fromtimestamp(a[0].posted_at, timezone.utc).day == 22 and a[1].salary.startswith("$38") and a[1].posted_at


def test_boards():
    g = boards.parse_greenhouse("s", {"jobs": [{"id": 1, "title": "Avionics Intern", "absolute_url": "https://x.co/1", "location": {"name": "Hawthorne, CA; Austin, TX"}, "company_name": "SpaceX", "first_published": "2026-12-16T20:46:08-05:00"}, {"id": 2, "title": "Accountant", "absolute_url": "https://x.co/2"}]})
    assert len(g) == 1 and g[0].locations == ["Hawthorne, CA", "Austin, TX"] and g[0].posted_at
    l = boards.parse_lever("zoox", [{"id": "a", "text": "Robotics Engineer", "hostedUrl": "https://l.co/a", "categories": {"commitment": "Intern", "location": "Foster City, CA"}, "createdAt": 1792604051949, "description": "<p>d</p>", "lists": [{"text": "Do", "content": "<li>x</li>"}]}])
    assert l[0].posted_at == 1792604051 and "<li>x</li>" in l[0].description
    a = boards.parse_ashby("ramp", {"jobs": [{"id": "1", "title": "SWE Intern", "jobUrl": "https://a.co", "isListed": False}, {"id": "2", "title": "SWE Intern", "jobUrl": "https://a.co", "location": "NYC", "secondaryLocations": [{"location": "SF"}]}]})
    assert [x.ref for x in a] == ["2"] and a[0].locations == ["NYC", "SF"]
    z = boards.parse_amazon({"jobs": [{"title": "SDE Intern", "id_icims": "9", "job_path": "/en/jobs/9/x", "city": "Toronto", "state": "ON", "country_code": "CAN", "posted_date": "December  5, 2026"}]})
    assert z[0].company == "Amazon" and z[0].posted_at


def test_board_links():
    f = boards.board_from_url
    assert f("https://boards.greenhouse.io/embed/job_board?for=Acme") == ("greenhouse", "acme") and f("https://job-boards.greenhouse.io/acme/jobs/1") == ("greenhouse", "acme")
    assert f("https://jobs.ashbyhq.com/Ramp/x") == ("ashby", "Ramp") and f("https://jobs.lever.co/zoox") == ("lever", "zoox") and f("https://example.com/careers") is None
    assert startups.boards_in_page('<a href="//[bad">x</a><a href="https://jobs.lever.co/acme/1">', "https://acme.com") == [("lever", "acme")]


def test_hn():
    hits = [{"objectID": "1", "parent_id": 7, "created_at_i": 1, "comment_text": "Acme (YC W24) | Firmware Intern | Toronto, ON | Onsite<p>We build robots"},
            {"objectID": "2", "parent_id": 1, "comment_text": "Are you taking interns? | x"}, {"objectID": "3", "parent_id": 7, "comment_text": "Beta | Engineer | Remote<p>No interns please"}]
    j = hn.parse_comments(7, hits)
    assert len(j) == 1 and (j[0].company, j[0].title) == ("Acme", "Firmware Intern")


def test_headlines():
    h = startups.parse_headline
    assert h("Zipline raises $200M Series G to expand") == {"company": "Zipline", "amount": "$200M", "millions": 200.0, "round": "Series G"}
    assert h("AI rollup startup Aries Global lands $500M in funding")["company"] == "Aries Global"
    assert h("Edmonton housing tech company raises $6.5 million Series A round", "Levven Electronics builds wireless lighting systems.")["company"] == "Levven Electronics"
    for bad in ("Fintech VC Ribbit Capital raises $1.5B across 3 new funds", "A crypto wunderkind raises $35M", "Brazil raises $10M", "Khosla Ventures raises $6B", "Agility expects $183M in expenses"):
        assert h(bad) is None


def test_articles():
    a = '<p>1. <a href="https://www.crunchbase.com/organization/d"><b>Databricks</b></a><b>, $4B, AI platform</b>: raised a Series M led by TPG</p><p>Then <a href="https://www.crunchbase.com/organization/x">Acme Labs</a> raised $43 million in Series B financing led by Y.</p><p><a href="https://www.crunchbase.com/organization/z">Zed</a> was bought for $60 billion.</p>'
    assert [(x["company"], x["amount"]) for x in startups.parse_article(a)] == [("Databricks", "$4B"), ("Acme Labs", "$43M")]


def test_browser_links():
    j = browser.extract("NVIDIA", [{"title": "Firmware Intern", "url": "https://n.wd5.myworkdayjobs.com/X/job/Armenia-Yerevan/F_JR1?q=intern", "row": "Firmware Intern\nPosted today"},
                                   {"title": "View all internships", "url": "https://n.com/a", "row": ""}, {"title": "Hardware Intern", "url": "https://n.com/b", "row": "Hardware Intern\nSanta Clara, CA"}])
    assert [(x.title, x.locations) for x in j] == [("Firmware Intern", ["Armenia, Yerevan"]), ("Hardware Intern", ["Santa Clara, CA"])]


def test_jobposting_and_urls():
    assert find_jobposting('<script type="application/ld+json">{"@graph":[{"@type":"JobPosting","description":"d"}]}</script>')["description"] == "d"
    assert is_public_url("https://example.com") and not any(map(is_public_url, ("http://localhost/x", "http://127.0.0.1", "http://192.168.1.1", "file:///etc/passwd", "http://169.254.169.254/")))


def test_closed_rows_and_loose_dates():
    now = datetime(2026, 12, 29, tzinfo=timezone.utc)
    a = feeds.parse_tables("""## Open
| Company | Role | Where and pay | Posted | Deadline | Status | &nbsp;Apply&nbsp; |
| --- | --- | --- | --- | --- | --- | --- |
| 🔥 **Acme&nbsp;Robotics** | NEW Firmware Intern ✨<br><sub>Embedded</sub> | Austin,&nbsp;TX<br><sub>$23/hr</sub> | Dec&nbsp;28 | 2027-01-15 | 🟢 Open | [Apply](https://a.test/1) |
| ↳ | Test Intern | Remote | 3 days ago | Rolling | 🔴 Closed | [Apply](https://a.test/2) |
<summary>Show 29 recently closed internships</summary>
| Company | Role | Location | Posted | Apply |
| --- | --- | --- | --- | --- |
| Beta | Old Intern | Reno | Jan 5 | [Apply](https://a.test/3) |
""", now)
    assert [j.active for j in a] == [True, False, False]
    j = a[0]
    assert (j.company, j.title, j.locations, j.salary, j.deadline) == ("Acme Robotics", "Firmware Intern", ["Austin, TX"], "$23/hr", "2027-01-15")
    assert [datetime.fromtimestamp(x.posted_at, timezone.utc).date().isoformat() for x in a] == ["2026-12-28", "2026-12-26", "2026-01-05"]


def test_one_table_per_company():
    md = "## Apple\n\n| Role | Location | Posted |\n|---|---|---|\n| [Firmware Intern](https://a.test/1) | Cupertino | 2026-12-01 |\n"
    assert [(j.company, j.title) for j in feeds.parse_tables(md, by_company=True)] == [("Apple", "Firmware Intern")]
    assert feeds.parse_tables(md) == []
