"""Rule-based category, term, level and work-authorization tagging."""
from __future__ import annotations

import re
from datetime import date

CATEGORIES = {
    "embedded": "Firmware & embedded", "robotics": "Robotics & controls", "hardware": "Hardware & mechanical",
    "swe": "Software", "ai": "AI & data", "product": "Product & design", "business": "Business & finance",
    "quant": "Quant & trading", "other": "Other",
}
_TITLE = [
    ("embedded", r"\bfirmware\b|\bembedded\b|\brtos\b|\bmicrocontroller|\bbsp\b|\bdevice driver|\bbare[- ]metal\b|\bbootloader|\bbios\b|\bflight software\b|\blow[- ]level software|\bkernel (engineer|develop)"),
    ("robotics", r"\brobot|\bcontrols?\b(?! (room|tower|analyst|account|associate|specialist))(?=.*\b(engineer|system|software|intern|co-?op|algorithm|develop))|\bmechatronic|\bautonom(y|ous)\b|\bgnc\b|\bguidance\b.*\bnavigation\b|\bmotion planning\b|\bslam\b|\bautopilot\b|\boptimus\b|\bperception\b|\bdrones?\b|\buav\b|\bself[- ]driving\b|\bmanipulation\b|\bautomation (engineer|control)|\bplc\b"),
    ("hardware", r"\bhardware\b|(?<!business )(?<!cyber )(?<!desk )\boperations engineer|\bengineering (and )?operations\b|\belectrical\b|\belectronics?\b|\bfpga\b|\basic\b|\bpcb\b|\brtl\b|\bsilicon\b|\bvlsi\b|\banalog\b|\bmixed[- ]signal\b|\brf\b|\bcircuit|\bsemiconductor|\bmechanical\b|\baerospace\b|\bavionics\b|\bpower (electronics|systems?)\b|\bdesign verification\b|\bphysical design\b|\bmanufacturing engineer|\bprocess engineer|\bindustrial engineer|\bvalidation\b|\bbattery\b|\boptic(s|al)\b|\bphotonic|\bpropulsion\b|\bstructur(es|al)\b|\bthermal\b|\bsoc\b|\bsignal integrity\b|\bvehicle engineer|\bcomputer engineer|\btest engineer|\bcivil\b|\bsignal processing\b|\bdigital (design|systems)|\b(ground |space )?systems? engineer|\bchemical engineer|\bquality engineer|\bphysics\b|\bmaintenance engineer|\bmaterials? (science|engineer)"),
    ("quant", r"\bquant(itative)?\b|\btrad(er|ing)\b"),
    ("ai", r"\bmachine learning\b|\bml\b|\bai\b|\bartificial intelligence\b|\bdata (scien|engineer|analy)|\bdeep learning\b|\bcomputer vision\b|\bnlp\b|\bllm|\bresearch (scientist|engineer)\b|\banalytics\b|\bapplied scien|\breinforcement learning\b|\bbusiness intelligence\b"),
    ("swe", r"\bsoftware\b|\bswe\b|\bsde\b|\bdeveloper\b|\bprogrammer\b|\bfull[- ]?stack\b|\bback[- ]?end\b|\bfront[- ]?end\b|\bweb\b|\bmobile\b|\bios\b|\bandroid\b|\bdevops\b|\bsre\b|\bsite reliability\b|\bcloud\b|\bcyber|\bsecurity engineer|\binformation (technology|security)\b|\bit (intern|support|co-?op)\b|\bplatform engineer|\binfrastructure engineer|\bqa\b|\bcompiler|\bnetwork engineer|\bcomputer science\b|\bforward deployed|\bsecurity (intern|analyst|admin|co-?op)|\bsystems? admin|\bit engineer"),
    ("product", r"\bproduct (manage|design|owner|strateg|operations|intern|analyst)|\bprogram manage|\bproject manage|\bux\b|\bui\b|\buser (experience|research)|\bgraphic design|\bdesigner\b|\bapm\b|\bgame design"),
    ("business", r"\bfinanc|\baccount(ing|ant|s)?\b|\baudit|\btax\b|\bmarketing\b|\bsales\b|\bbusiness\b|\bconsult|\bstrategy\b|(?<!engineering )(?<!engineering and )\boperations\b(?! engineer)|\bbusiness operations\b|\bsupply chain\b|\bprocurement\b|\bsourcing\b|\blogistics\b|\bhuman resources\b|\bhr\b|\brecruit|\btalent\b|\bpeople\b|\bcommunications?\b|\bpublic relations\b|\bbrand\b|\bsocial media\b|\bcontent\b|\binvest(ment|or)|\bbanking\b|\bcorporate\b|\bactuar|\brisk\b|\bunderwrit|\bcompliance\b|\blegal\b|\bcustomer (success|experience|support)|\bgrowth\b|\bmerchandis|\bbuyer\b|\beconom|\btreasury\b|\bprivate equity\b|\bventure\b|\bwealth\b|\badministrative\b|\bpartnerships?\b|\bevents?\b|\breal estate\b|\bpolicy\b|\bfunds?\b|\bacquisitions?\b|\bpublicist\b|\bmanagement consult|\bcomptab|\bressources humaines\b|\bleadership\b|\bmba\b"),
]
_TITLE = [(c, re.compile(rx, re.I)) for c, rx in _TITLE]
_HINT = {"software": "swe", "software engineering": "swe", "hardware": "hardware", "ai/ml/data": "ai", "data science, ai & machine learning": "ai",
         "product": "product", "product management": "product", "quant": "quant"}


def categories(title: str, hint: str = "", description: str = "") -> list[str]:
    """Every category the title fits, most specific first."""
    found = [c for c, rx in _TITLE if rx.search(title)]
    # "Robotics Software Intern" is robotics first; plain "AI Hardware" is hardware first.
    if not found and (h := _HINT.get(hint.lower().strip())):
        found = [h]
    if not found and description:
        text = description[:6000]
        hits = {c: len(rx.findall(text)) for c, rx in _TITLE if c in ("embedded", "robotics", "hardware", "swe", "ai")}
        best = max(hits, key=hits.get)
        if hits[best] >= 4:
            found = [best]
    return found or ["other"]


# ---------------------------------------------------------------------- terms
_SEASON = {"autumn": "Fall", "fall": "Fall", "winter": "Winter", "spring": "Spring", "summer": "Summer"}
_MONTH_SEASON = {1: "Winter", 2: "Winter", 3: "Spring", 4: "Spring", 5: "Summer", 6: "Summer", 7: "Summer", 8: "Fall", 9: "Fall", 10: "Fall", 11: "Fall", 12: "Winter"}
_MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_SEASON_RX = r"(spring|summer|fall|autumn|winter)"


def _title_terms(text: str) -> list[str]:
    out: list[str] = []

    def add(season: str, year: str | int) -> None:
        y = int(year)
        t = f"{_SEASON[season.lower()]} {y + 2000 if y < 100 else y}"
        if t not in out:
            out.append(t)

    # "Spring/Summer 2027", "Summer or Fall 2027": the year applies to each season listed.
    for m in re.finditer(rf"\b{_SEASON_RX}((?:\s*(?:/|,|&|and|or|-)\s*{_SEASON_RX})*)[\s,\-']*(20\d\d|'\d\d)\b", text, re.I):
        for s in re.findall(_SEASON_RX, m[0], re.I):
            add(s, m[m.lastindex].strip("'"))
    for m in re.finditer(rf"\b(20\d\d)[\s,\-:]*{_SEASON_RX}\b", text, re.I):
        add(m[2], m[1])
    return out


def terms(title: str, given: list[str], description: str = "") -> list[str]:
    clean = [t for g in given for t in _title_terms(g)]
    if clean:
        return list(dict.fromkeys(clean))
    if t := _title_terms(title):
        return t
    if m := re.search(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(20\d\d)\b", title, re.I):
        return [f"{_MONTH_SEASON[_MONTHS[m[1].lower()]]} {m[2]}"]
    # Body text mentions many dates (graduation, company history), so accept only an unambiguous term.
    body = _title_terms(re.sub(r"<[^>]+>", " ", description)[:8000])
    body = [t for t in body if not re.search(rf"graduat\w*[^.]{{0,60}}{t}", description, re.I)]
    return body if 0 < len(body) <= 2 else []


_TERM_END = {"Winter": (4, 30), "Spring": (6, 15), "Summer": (9, 5), "Fall": (12, 31)}


def term_past(term_list: list[str], today: date | None = None) -> bool:
    """True when every listed term has already ended."""
    today = today or date.today()
    ends = [date(int(t.split()[1]), *_TERM_END[t.split()[0]]) for t in term_list]
    return bool(ends) and max(ends) < today


def upcoming_terms(today: date | None = None) -> list[str]:
    """The next two years of terms, offered before any postings are collected."""
    today = today or date.today()
    every = [f"{s} {y}" for y in range(today.year, today.year + 3) for s in ("Winter", "Spring", "Summer", "Fall")]
    return [t for t in every if not term_past([t], today)][:8]


# --------------------------------------------------------------- level & auth
def levels(title: str, degrees: list[str], description: str = "") -> list[str]:
    out = []
    d = " ".join(degrees).lower()
    if "bachelor" in d or "associate" in d or "undergrad" in d: out.append("undergrad")
    if "master" in d: out.append("masters")
    if "phd" in d or "doctor" in d: out.append("phd")
    if re.search(r"\bph\.?d\b|\bdoctoral\b", title, re.I): return ["phd"]
    if re.search(r"\bmba\b", title, re.I): return ["mba"]
    if re.search(r"\bmaster'?s?\b|\bgraduate intern|\bm\.?s\.? intern", title, re.I) and not re.search(r"undergrad", title, re.I):
        return ["masters"]
    if re.search(r"\bundergrad", title, re.I): return ["undergrad"]
    if out: return out
    t = re.sub(r"<[^>]+>", " ", description)[:10000]
    if re.search(r"[Bb]achelor|\bB\.?S\.?c?\b|\bB\.?A\.?Sc\b|[Uu]ndergraduate", t): out.append("undergrad")
    pursuing = r"(?:pursuing|enrolled|candidate|working toward|student)[^.]{0,80}"
    if re.search(pursuing + r"(?:[Mm]aster'?s|\bM\.?S\.?c?\b|[Gg]raduate degree)", t): out.append("masters")
    if re.search(pursuing + r"\bPh\.?D\b", t): out.append("phd")
    return out


_US_PERSON = re.compile(
    r"\bITAR\b|must be (?:a |an )?(?:u\.?s\.?|united states) (?:citizen|person|national)|u\.?s\.? citizenship (?:is )?(?:required|and)|(?:active|obtain|eligible for|eligibility for)[^.]{0,50}security clearance|u\.?s\.? person status", re.I)
_NO_SPONSOR = re.compile(
    r"(?:not|unable to|cannot|won'?t|does not|do not|no)\b[^.]{0,60}\bsponsor|without (?:the need for )?(?:current or future )?(?:visa |employment |immigration )?sponsorship|sponsorship (?:is )?not (?:available|offered|provided)", re.I)


def work_auth(given: str, description: str) -> str:
    """'us_person' | 'no_sponsor' | 'sponsors' | '' (not stated)."""
    g = given.lower()
    if "citizen" in g: return "us_person"
    if "does not offer" in g: return "no_sponsor"
    t = re.sub(r"<[^>]+>", " ", description)
    if _US_PERSON.search(t): return "us_person"
    if _NO_SPONSOR.search(t): return "no_sponsor"
    return "sponsors" if "offers sponsorship" in g else ""
