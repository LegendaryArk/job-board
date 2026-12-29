"""Turn messy titles, companies, URLs and locations into comparable values."""
from __future__ import annotations

import html
import re
from urllib.parse import parse_qsl, urlencode, urlparse

# ------------------------------------------------------------------ companies
_SUFFIX = re.compile(r"\b(inc|incorporated|llc|ltd|limited|corp|corporation|co|company|plc|gmbh|ag|sa|lp|llp|holdings?)\b\.?", re.I)
_ALIASES = {
    "advanced micro devices": "amd", "amazon web services": "amazon", "aws": "amazon", "amazon com": "amazon",
    "amazon com services": "amazon", "tesla motors": "tesla", "nvidia ai": "nvidia", "google deepmind": "google",
    "texas instruments ti": "texas instruments", "ti": "texas instruments", "facebook": "meta", "meta platforms": "meta",
    "space exploration technologies": "spacex", "adi": "analog devices", "international business machines": "ibm",
}


def company_key(name: str) -> str:
    n = html.unescape(name or "").lower().replace("&", " and ")
    n = re.sub(r"\(.*?\)", " ", n)
    n = _SUFFIX.sub(" ", re.sub(r"[^\w\s]", " ", n))
    n = " ".join(n.split())
    return _ALIASES.get(n, n) or (name or "").strip().lower()


# --------------------------------------------------------------------- titles
_TERM_NOISE = re.compile(
    r"\b(spring|summer|fall|autumn|winter)\b|\b20\d\d\b|\b(intern|interns|internship|internships|co-?op|coop|student)\b", re.I)


def title_key(title: str) -> str:
    t = html.unescape(title or "").lower().replace("&", " and ")
    t = re.sub(r"\((?:[^()]*\b(?:spring|summer|fall|winter|20\d\d)\b[^()]*)\)", " ", t)
    t = _TERM_NOISE.sub(" ", t)
    return " ".join(re.sub(r"[^\w+#]+", " ", t).split())


_INTERN = re.compile(
    r"\bintern(s|ship|ships)?\b|\bco-?op(s)?\b|\bcooperative education\b|\bstagiaire\b|\bstage\b(?=.*\b(été|hiver|automne)\b)"
    r"|\b(praktikum|praktikant\w*|werkstudent\w*)\b|实习|\bworking student\b|\bstudent (researcher|developer|engineer|programmer)\b", re.I)
_NOT_INTERN = re.compile(
    r"\b(manager|lead|coordinator|director|recruiter|head|specialist|partner)\b.*\b(internships?|co-?op|intern) programs?\b"
    r"|\bintern(ship)?s? (program|programme) (manager|lead|coordinator|director)\b|\bcampus recruiter\b", re.I)


def is_internship(title: str, employment_type: str = "") -> bool:
    if _NOT_INTERN.search(title or ""):
        return False
    return bool(_INTERN.search(title or "")) or bool(re.search(r"\bintern", employment_type or "", re.I))


# ----------------------------------------------------------------------- URLs
_TRACKING = re.compile(r"^(utm_|ref$|referrer$|source$|src$|gh_src|lever-|trk|mode$|iis|jobboardsource|__)", re.I)


def canonical_url(url: str) -> str:
    """A key that is equal for two links to the same posting."""
    u = urlparse(html.unescape((url or "").strip()))
    host, path = u.netloc.lower().removeprefix("www."), u.path.rstrip("/")
    q = dict(parse_qsl(u.query))
    if gh := q.get("gh_jid"):
        return f"greenhouse:{gh}"
    if "greenhouse.io" in host and (m := re.search(r"/jobs/(\d+)", path)):
        return f"greenhouse:{m[1]}"
    if host.endswith("greenhouse.io") and q.get("token"):
        return f"greenhouse:{q['token']}"
    uuid = re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", path, re.I)
    if "lever.co" in host and uuid:
        return f"lever:{uuid[0].lower()}"
    if "ashbyhq.com" in host and uuid:
        return f"ashby:{uuid[0].lower()}"
    if "smartrecruiters.com" in host and (m := re.search(r"/(\d{9,})", path)):
        return f"smartrecruiters:{m[1]}"
    if "amazon.jobs" in host and (m := re.search(r"/jobs/(\d+)", path)):
        return f"amazon:{m[1]}"
    if "workable.com" in host and (m := re.search(r"/j/(\w+)", path)):
        return f"workable:{m[1].upper()}"
    if "tesla.com" in host and (m := re.search(r"(\d{5,})$", path)):
        return f"tesla:{m[1]}"
    if "myworkdayjobs.com" in host and (m := re.search(r"_([A-Za-z]*-?\d[\w-]*?)(?:-\d{1,2})?(?:/apply.*)?$", path)):
        return f"workday:{host.split('.')[0]}:{m[1].upper()}"
    if host == "jobs.apple.com" and (m := re.search(r"/details/(\d{6,})", path)):
        return f"apple:{m[1]}"
    if "/careers" in path and (m := re.search(r"/job/(\d{9,})", path)):
        return f"eightfold:{m[1]}"
    if "/careers" in path and q.get("pid", "").isdigit() and len(q["pid"]) >= 9:
        return f"eightfold:{q['pid']}"
    keep = sorted((k, v) for k, v in q.items() if not _TRACKING.match(k))
    path = re.sub(r"/(apply|application)$", "", path)
    return f"{host}{path}" + (f"?{urlencode(keep)}" if keep else "")


# ------------------------------------------------------------------ locations
US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado", "CT": "Connecticut",
    "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
    "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah",
    "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming", "PR": "Puerto Rico",
}
CA_PROVINCES = {
    "ON": "Ontario", "QC": "Quebec", "BC": "British Columbia", "AB": "Alberta", "MB": "Manitoba", "SK": "Saskatchewan",
    "NS": "Nova Scotia", "NB": "New Brunswick", "NL": "Newfoundland", "PE": "Prince Edward Island",
}
_COUNTRIES = {
    "US": "united states|united states of america|usa|u.s.|u.s.a.|us", "CA": "canada|can", "GB": "united kingdom|uk|england|scotland|wales|gbr|gb",
    "DE": "germany|deutschland|deu|de", "FR": "france|fra|fr", "NL": "netherlands|nld|nl", "IE": "ireland|irl|ie", "CH": "switzerland|che|ch",
    "SE": "sweden|swe|se", "PL": "poland|pol|pl", "ES": "spain|esp|es", "IT": "italy|ita|it", "PT": "portugal|prt|pt", "AT": "austria|aut|at",
    "RO": "romania|rou|ro", "HU": "hungary|hun|hu", "CZ": "czech republic|czechia|cze|cz", "RS": "serbia|srb|rs", "IL": "israel|isr", "IN": "india|ind",
    "CN": "china|chn|cn", "TW": "taiwan|twn|tw", "JP": "japan|jpn|jp", "KR": "south korea|korea|kor|kr", "SG": "singapore|sgp|sg",
    "HK": "hong kong|hkg|hk", "MY": "malaysia|mys|my", "VN": "vietnam|vnm|vn", "TH": "thailand|tha|th", "PH": "philippines|phl|ph",
    "ID": "indonesia|idn", "AU": "australia|aus|au", "NZ": "new zealand|nzl|nz", "BR": "brazil|bra|br", "MX": "mexico|mex|mx",
    "AR": "argentina|arg", "CO": "colombia|col", "AE": "united arab emirates|uae|are|ae", "SA": "saudi arabia|sau", "TR": "turkey|türkiye|tur|tr",
    "ZA": "south africa|zaf|za", "DK": "denmark|dnk|dk", "NO": "norway|nor|no", "FI": "finland|fin|fi", "BE": "belgium|bel|be",
    "LU": "luxembourg|lux|lu", "EG": "egypt|egy|eg", "CR": "costa rica|cri|cr", "GR": "greece|grc|gr", "UA": "ukraine|ukr|ua", "CL": "chile|chl", "PE": "peru|per", "PK": "pakistan|pak", "BD": "bangladesh|bgd", "BG": "bulgaria|bgr", "SK": "slovakia|svk", "LT": "lithuania|ltu", "EE": "estonia|est", "MA": "morocco|mar", "NG": "nigeria|nga", "KE": "kenya|ken",
}
_COUNTRY = {alias: code for code, names in _COUNTRIES.items() for alias in names.split("|")}
_STATE_NAME = {v.lower(): ("US", k) for k, v in US_STATES.items()} | {v.lower(): ("CA", k) for k, v in CA_PROVINCES.items()} | {"québec": ("CA", "QC")}
_CITY = {
    **dict.fromkeys(["toronto", "waterloo", "vancouver", "montreal", "montréal", "ottawa", "calgary", "markham", "kitchener", "mississauga",
                     "edmonton", "winnipeg", "quebec city", "burnaby", "kanata", "greater toronto area"], "CA"),
    **dict.fromkeys(["san francisco", "sf", "new york", "nyc", "new york city", "seattle", "austin", "boston", "chicago", "los angeles", "san jose",
                     "palo alto", "mountain view", "sunnyvale", "santa clara", "menlo park", "san mateo", "redwood city", "foster city", "denver",
                     "san diego", "atlanta", "bay area", "san francisco bay area", "south san francisco", "pittsburgh", "washington dc",
                     "washington, d.c.", "philadelphia", "houston", "dallas", "miami", "el segundo", "hawthorne", "cupertino", "fremont"], "US"),
    "london": "GB", "berlin": "DE", "munich": "DE", "paris": "FR", "amsterdam": "NL", "dublin": "IE", "zurich": "CH", "zürich": "CH",
    "tel aviv": "IL", "abu dhabi": "AE", "dubai": "AE", **dict.fromkeys(["washington d.c", "washington dc", "south sf", "brooklyn", "manhattan", "ann arbor", "new york city area", "ashburn", "los angeles - greater area", "detroit", "irvine", "santa monica", "long beach", "oakland", "berkeley", "minneapolis", "baltimore", "phoenix", "salt lake city"], "US"),
     "bangalore": "IN", "bengaluru": "IN", "hyderabad": "IN", "shanghai": "CN", "beijing": "CN", "shenzhen": "CN",
    "tokyo": "JP", "seoul": "KR", "sydney": "AU", "stockholm": "SE", "warsaw": "PL", "barcelona": "ES", "madrid": "ES",
}
_REMOTE = re.compile(r"\bremote\b|\banywhere\b|\bwork from home\b", re.I)


def parse_location(loc: str) -> dict:
    """-> {city, region, country, remote}. Unknown parts are empty, never guessed."""
    raw = " ".join(html.unescape(loc or "").split())
    out = {"city": "", "region": "", "country": "", "remote": bool(_REMOTE.search(raw))}
    cleaned = re.sub(r"\b(remote|hybrid|on-?site|in[- ]office|office|hq|headquarters)\b", " ", raw, flags=re.I)
    cleaned = re.sub(r"\b(in|within)\b\s+", " ", cleaned, flags=re.I) if out["remote"] else cleaned
    parts = [p.strip(" .-") for p in re.split(r"[,/|()•;]|\s[-–]\s", cleaned)]
    parts = [p for p in parts if p]
    if not parts:
        return out
    # "Los Angeles CA", "Frisco, Texas 75034", "WI-Janesville"
    fixed = []
    for p in parts:
        p = re.sub(r"\s+\d{5}(-\d{4})?$", "", p)
        if (m := re.fullmatch(r"([A-Z]{2})-([A-Z][a-z].*)", p)) and (m[1] in US_STATES or m[1] in CA_PROVINCES):
            fixed += [m[2], m[1]]
        elif (m := re.fullmatch(r"(.+[a-z])\s+([A-Z]{2})", p)) and (m[2] in US_STATES or m[2] in CA_PROVINCES):
            fixed += [m[1], m[2]]
        else:
            fixed.append(p)
    parts = [p for p in fixed if p]
    low = [p.lower() for p in parts]
    # Region first: "San Francisco, CA" means California, while "Toronto, ON, CA" means Canada.
    for p, l in zip(parts, low):
        if p in CA_PROVINCES:
            out.update(region=p, country="CA"); break
        if l in _STATE_NAME and not (l == "new york" and len(parts) > 1 and l not in low[1:] and l == low[0]):
            out["country"], out["region"] = _STATE_NAME[l]; break
    if not out["region"]:
        for i, p in enumerate(parts):
            if p in US_STATES and (i > 0 or len(parts) == 1):
                explicit = next((_COUNTRY[l] for j, l in enumerate(low) if j != i and l in _COUNTRY and len(l) > 2), None)
                if explicit in (None, "US"):
                    out.update(region=p, country="US"); break
    if not out["country"]:
        hits = [_COUNTRY[l] for l in low if l in _COUNTRY]
        if hits:
            out["country"] = hits[0] if len(low[0]) <= 3 else hits[-1]
    if not out["country"]:
        out["country"] = next((_CITY[l] for l in low if l in _CITY), "")
    for p, l in zip(parts, low):
        is_place = l in _COUNTRY or p in US_STATES or p in CA_PROVINCES or (l in _STATE_NAME and l != "new york")
        if not is_place and not re.fullmatch(r"[\d\s]+|\+\d+.*|multiple locations|various.*", l):
            out["city"] = p; break
    return out


def city_in_title(title: str) -> str:
    """'RF Intern - Shanghai' -> 'Shanghai', for lists that show the city only in the title."""
    tail = re.split(r"\s[-–]\s|,\s|\(", title)[-1].strip(" )")
    return tail if tail.lower() in _CITY else ""


def city_set(locations: list[str]) -> set[str]:
    alias = {"nyc": "new york", "new york city": "new york", "sf": "san francisco", "montréal": "montreal"}
    cities = (parse_location(l)["city"].lower() for l in locations)
    return {alias.get(c, c) for c in cities if c}
