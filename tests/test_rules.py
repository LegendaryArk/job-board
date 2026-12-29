from datetime import date
import pytest
from jobboard import classify, scoring
from jobboard.normalize import canonical_url, company_key, is_internship, parse_location, title_key
from jobboard.skills import find_skills


@pytest.mark.parametrize("loc,city,region,country", [
    ("San Francisco, CA", "San Francisco", "CA", "US"), ("Toronto, ON, CA", "Toronto", "ON", "CA"), ("Waterloo, Ontario, Canada", "Waterloo", "ON", "CA"),
    ("New York, NY", "New York", "NY", "US"), ("New York, New York, United States", "New York", "NY", "US"), ("Seattle, WA, USA", "Seattle", "WA", "US"), ("Shanghai", "Shanghai", "", "CN"),
    ("Frisco, Texas 75034", "Frisco", "TX", "US"), ("Los Angeles CA", "Los Angeles", "CA", "US"), ("US, CA, Santa Clara", "Santa Clara", "CA", "US"),
    ("Hyderabad, IND", "Hyderabad", "", "IN"), ("Munich, Germany", "Munich", "", "DE"), ("London, UK", "London", "", "GB"), ("Remote", "", "", "")])
def test_locations(loc, city, region, country):
    p = parse_location(loc)
    assert (p["city"], p["region"], p["country"]) == (city, region, country)


def test_remote():
    p = parse_location("Remote in Canada")
    assert p["remote"] and p["country"] == "CA"


@pytest.mark.parametrize("a,b", [
    ("https://boards.greenhouse.io/spacex/jobs/123?gh_jid=123", "https://job-boards.greenhouse.io/spacex/jobs/123?utm_source=x"),
    ("https://jobs.lever.co/zoox/8befaec7-bb9f-4cf3-a48c-46b5e3886bf3", "https://jobs.lever.co/zoox/8befaec7-bb9f-4cf3-a48c-46b5e3886bf3/apply?ref=simplify"),
    ("https://amazon.jobs/en/jobs/105/title-a", "https://www.amazon.jobs/en/jobs/105"),
    ("https://nvidia.wd5.myworkdayjobs.com/en-US/X/job/US-CA/Intern_JR2031603", "https://nvidia.wd5.myworkdayjobs.com/X/job/Other/Intern_JR2031603-1?q=intern"),
    ("https://jobs.apple.com/en-us/details/200676912-3715/a?team=S", "https://jobs.apple.com/en-us/details/200676912/b"),
    ("https://www.example.com/jobs/5/?utm_campaign=a", "https://example.com/jobs/5")])
def test_same_posting(a, b):
    assert canonical_url(a) == canonical_url(b)


def test_different_postings():
    assert canonical_url("https://x.com/job?id=1") != canonical_url("https://x.com/job?id=2")


def test_names():
    assert company_key("Advanced Micro Devices, Inc.") == company_key("AMD")
    assert company_key("Analog Devices (ADI)") == "analog devices"
    assert title_key("Firmware Engineer Intern (Summer 2027)") == title_key("Firmware Engineer Internship - Fall 2027") == "firmware engineer"


@pytest.mark.parametrize("title,yes", [("Embedded Intern", True), ("Firmware Co-op", True), ("Software Engineer, Internal Tools", False), ("International Tax Analyst", False), ("Manager, Internship Programs", False),
                                       ("Senior Engineer", False), ("Data Scientist Internship", True), ("Intern Program Coordinator", False)])
def test_is_internship(title, yes):
    assert is_internship(title) is yes


@pytest.mark.parametrize("title,cat", [
    ("Embedded Software Engineer Intern", "embedded"), ("Firmware Intern", "embedded"), ("Robotics Software Intern", "robotics"), ("Controls Engineering Co-op", "robotics"), ("ASIC Design Verification Intern", "hardware"),
    ("Mechanical Engineering Intern", "hardware"), ("Backend Developer Intern", "swe"), ("Machine Learning Intern", "ai"), ("Finance Intern", "business"), ("Test and Operations Engineering Intern", "hardware"), ("Data Center Engineering Operations Intern", "hardware"), ("Business Operations Engineer Intern", "business"), ("Operations Intern", "business"), ("Marketing Co-op", "business"), ("Product Management Intern", "product"),
    ("Quantitative Trader Intern", "quant"), ("Chef Intern", "other")])
def test_category(title, cat):
    assert classify.categories(title)[0] == cat


def test_terms():
    assert classify.terms("SWE Intern - Spring/Summer 2027", []) == ["Spring 2027", "Summer 2027"]
    assert classify.terms("2027 Summer Intern", []) == ["Summer 2027"]
    assert classify.terms("Co-op May 2027", []) == ["Summer 2027"]
    assert classify.terms("Intern", ["Fall 2027"]) == ["Fall 2027"]
    assert classify.terms("Intern", [], "Candidates must graduate by Spring 2028") == [] and classify.terms("Intern", []) == []
    assert classify.term_past(["Summer 2026"], date(2026, 12, 29)) and not classify.term_past(["Summer 2026", "Summer 2027"], date(2026, 12, 29)) and not classify.term_past([])


def test_upcoming_terms():
    t = classify.upcoming_terms(date(2026, 12, 29))
    assert "Summer 2026" not in t and "Summer 2027" in t and "Fall 2028" in classify.upcoming_terms(date(2027, 1, 1)) and len(t) == 8


def test_levels_and_auth():
    assert classify.levels("PhD Research Intern", []) == ["phd"]
    assert classify.levels("Intern", [], "A master's is a plus.") == []
    assert classify.levels("Intern", [], "Currently pursuing a Bachelor's or Master's degree") == ["undergrad", "masters"]
    assert classify.work_auth("", "Must be a U.S. citizen") == "us_person" and classify.work_auth("", "to comply with ITAR") == "us_person"
    assert classify.work_auth("", "We are unable to provide visa sponsorship") == "no_sponsor" and classify.work_auth("Other", "We sponsor a robotics team") == ""


def test_skills():
    assert {"C", "C++", "RTOS", "STM32", "SPI"} <= find_skills("C/C++ on STM32 with FreeRTOS over SPI")
    s = find_skills("You will excel in a fast team. Go above and beyond. Our sales team spans R&D and Java.")
    assert s == {"Java"}
    assert "JavaScript" in find_skills("JavaScript.") and "Java" not in find_skills("JavaScript.")


def job(**k):
    return {"categories": ["embedded"], "terms": ["Summer 2027"], "locations": ["Toronto, ON"], "levels": [], "skills": ["C", "RTOS", "SPI"], "auth": "", "description": "x"} | k


P = {"categories": ["embedded", "swe"], "terms": ["Summer 2027"], "countries": ["CA", "US"], "cities": ["Toronto"], "level": "undergrad", "authorized": ["CA"], "us_person": False}


def test_scoring():
    best = scoring.score(job(), P, {"C", "RTOS", "SPI"})
    assert best["score"] > 90 and best["missing"] == []
    assert scoring.score(job(categories=["business"]), P, {"C"})["score"] < 60
    assert scoring.score(job(description=""), P, {"C", "RTOS", "SPI"})["score"] < best["score"]
    assert scoring.score(job(levels=["phd"]), P, {"C", "RTOS", "SPI"})["score"] <= 45
    assert scoring.score(job(auth="us_person"), P, {"C"})["score"] <= 25 and scoring.score(job(auth="us_person"), P | {"us_person": True}, {"C", "RTOS", "SPI"})["score"] > 90
    assert scoring.score(job(auth="no_sponsor", locations=["Austin, TX"]), P, {"C"})["score"] <= 35 and scoring.score(job(auth="no_sponsor"), P, {"C", "RTOS", "SPI"})["score"] > 90
