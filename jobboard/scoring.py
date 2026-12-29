"""Match score without AI: transparent weights and stated reasons."""
from __future__ import annotations

from .normalize import parse_location
from .skills import expand

WEIGHTS = {"field": 40, "skills": 30, "term": 12, "location": 12, "level": 6}


def score(job: dict, profile: dict, resume_skills: set[str]) -> dict:
    """job uses decoded lists: categories, terms, locations, levels, skills."""
    good, bad, parts = [], [], {}
    want = profile.get("categories") or []
    cats = job["categories"]
    if want:
        hit = [c for c in cats if c in want]
        if hit:
            rank = want.index(hit[0])
            parts["field"] = max(0.7, 1 - 0.08 * rank) if cats[0] in want else 0.75
            good.append("In your target field")
        else:
            parts["field"] = 0.1 if cats == ["other"] else 0
            bad.append("Outside your target fields")

    job_skills = set(job["skills"])
    have = expand(resume_skills)
    matched, missing = sorted(job_skills & have), sorted(job_skills - have)
    if resume_skills and len(job_skills) >= 3:
        parts["skills"] = min(1.0, len(matched) / len(job_skills) * 1.25)
        good.append(f"{len(matched)} of {len(job_skills)} listed skills on your resume")
    elif resume_skills and job_skills and matched:
        good.append("Matches " + ", ".join(matched))

    if t := profile.get("terms"):
        if not job["terms"]:
            parts["term"] = 0.5
        elif set(t) & set(job["terms"]):
            parts["term"] = 1; good.append("Right term")
        else:
            parts["term"] = 0; bad.append("Different term: " + ", ".join(job["terms"]))

    if countries := profile.get("countries"):
        locs = [parse_location(l) for l in job["locations"]]
        known = {l["country"] for l in locs if l["country"]}
        cities = {c.lower() for c in profile.get("cities") or []}
        if known & set(countries):
            near = any(l["city"].lower() in cities for l in locs)
            parts["location"] = 1 if near or not cities else 0.8
            good.append("In a preferred city" if near else "In a preferred country")
        elif not known:
            parts["location"] = 0.5
        else:
            parts["location"] = 0; bad.append("Outside your preferred countries")

    if level := profile.get("level"):
        if not job["levels"]:
            parts["level"] = 0.6
        elif level in job["levels"]:
            parts["level"] = 1
        else:
            parts["level"] = 0; bad.append("Asks for " + "/".join(job["levels"]))

    total = sum(WEIGHTS[k] for k in parts)
    value = round(100 * sum(WEIGHTS[k] * v for k, v in parts.items()) / total) if total else 0
    # Without a description the skills are unverified, so a perfect title cannot look like a perfect match.
    verified = bool(job.get("description") or (job.get("given") or {}).get("hints"))
    if not verified:
        value = round(value * 0.82)
    # Hard mismatches cap the score instead of being averaged away.
    if profile.get("level") and parts.get("level") == 0:
        value = min(value, 45)
    auth = profile.get("authorized") or []
    us_only = {parse_location(l)["country"] for l in job["locations"]} == {"US"}
    if job.get("auth") == "us_person" and not profile.get("us_person"):
        value = min(value, 25); bad.append("Requires a US person or clearance")
    elif job.get("auth") == "no_sponsor" and us_only and "US" not in auth:
        value = min(value, 35); bad.append("Says it does not sponsor visas")
    return {"score": value, "good": good, "bad": bad, "matched": matched, "missing": missing,
            "confidence": "full" if verified else "title"}
