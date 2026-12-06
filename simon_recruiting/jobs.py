"""The MBA jobs feed: fetch openings from employers' public job boards, keep the MBA-track ones, score them.

Sources (see companies.py):
- Greenhouse, Lever and Ashby public job-board APIs for ~60 employers that hire MBAs
- Amazon's own job search (amazon.jobs), searched for "MBA"
- optional: JSearch (RapidAPI), which aggregates LinkedIn, Indeed, Glassdoor and ZipRecruiter listings
  from Google for Jobs. Set JSEARCH_API_KEY to turn it on.

Every job is classified by function (Product, Strategy & Ops, ...) and level from its title, checked for
an MBA mention in its description, and given an "MBA fit" score used to rank the jobs of the week. What
its description says about visa sponsorship is read too (sponsorship.py).

    python jobs.py              # fetch everything and print a summary
    python jobs.py --snapshot   # also save data/jobs_snapshot.json.gz, the fallback when sources are down
"""
import argparse
import concurrent.futures as futures
import html
import json
import os
import re
import threading
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests

import sponsorship
from companies import EMPLOYERS, Employer
from config import DATA_DIR, USER_AGENT, jsearch_key, load_settings

SNAPSHOT_FILE = DATA_DIR / "jobs_snapshot.json.gz"
HEADERS = {"User-Agent": USER_AGENT}
TIMEOUT = 25
# Thousands of postings each: list titles only, then fetch the descriptions of the MBA-track ones one by one
LIGHT_BOARDS = {"spacex", "andurilindustries"}
DETAILS: dict[str, dict] = {}  # board token -> {posting id: description}, kept between refreshes

COLUMNS = ["id", "title", "company", "industry", "location", "remote", "posted", "url", "source", "department",
           "description", "salary", "function", "level", "mba_mentioned", "score", "why",
           "visa_text", "visa_posting", "visa_quote"]  # what the posting says about visas (sponsorship.py)
VISA_DEFAULTS = {"visa_text": "", "visa_posting": sponsorship.NOT_STATED, "visa_quote": ""}

# ---------------------------------------------------------------- classifying titles

FUNCTIONS = [  # first match wins, so the more specific patterns come first
    ("Marketing", r"product marketing|brand (manager|management|marketing|strategy)|marketing (manager|lead|strategy)"
                  r"|lifecycle marketing|growth marketing|category manag|merchandis|consumer insights|pricing"),
    ("Product", r"product (manager|management|lead|owner)|\bpm\b|product strategy"),
    ("Corp Dev & Finance", r"corporate development|corp ?dev|\bm&a\b|fp&a|financial planning|strategic finance"
                           r"|finance (manager|lead|partner|director)|business finance|treasury|investor relations"
                           r"|investment|private equity|venture|capital markets|valuation"),
    ("Strategy & Ops", r"strategy|strategic (initiatives|planning|projects|operations)|business operations|bizops"
                       r"|biz ops|chief of staff|special projects|office of the ceo|transformation"),
    ("Consulting", r"\bconsultant\b|consulting|engagement manager|advisory|client service"),
    ("General Management", r"general manager|\bgm\b|launch lead|city lead|business lead|head of business"
                           r"|business unit lead|rotational|leadership (development )?program"),
    ("Biz Dev & Partnerships", r"business development (manager|lead|director|associate)|partnerships?|alliances"),
    ("Marketing", r"marketing|\bbrand\b|go-to-market|\bgtm\b|growth (manager|lead)"),
    ("Operations", r"operations (manager|lead|associate|planning)|supply chain|procurement|sourcing|logistics"
                   r"|demand planning|program manager|fulfillment"),
    ("Analytics", r"business analyst|strategy analyst|analytics (lead|manager)|insights (manager|lead)"),
]
FUNCTIONS = [(name, re.compile(pattern, re.I)) for name, pattern in FUNCTIONS]
CORE_FUNCTIONS = {"Product", "Strategy & Ops", "Corp Dev & Finance", "Consulting", "General Management", "Marketing"}

NOT_MBA_TRACK = re.compile(
    r"engineer|developer|scientist|designer|research(er)?\b|recruit|sourcer|counsel|attorney|paralegal|legal"
    r"|account executive|sales (representative|development)|business development rep|\bbdr\b|\bsdr\b"
    r"|account manager|customer (success|experience|support)|support (specialist|associate)|technician|mechanic"
    r"|nurse|driver|warehouse|cashier|restaurant|retail associate|store|editor|executive assistant|administrative"
    r"|accountant|accounting|payroll|\btax\b|audit|compliance|security|solutions? (consultant|architect|engineer)"
    r"|implementation consultant|consulting architect|creative director|copywriter|teacher|coach|instructor"
    r"|data analyst|it (manager|support)|technical program|\btpm\b|\bsre\b|machine learning|software",
    re.I)
MBA_TEXT = re.compile(r"\bM\.?B\.?A\b|master'?s (?:degree )?in business|business school|post-?MBA", re.I)
SALARY = re.compile(r"\$\s?(\d{2,3}(?:,\d{3})+|\d{2,3}(?:\.\d+)?\s?[kK])(?:\.\d\d)?\s*(?:USD)?\s*(?:-|–|—|to)\s*"
                    r"\$?\s?(\d{2,3}(?:,\d{3})+|\d{2,3}(?:\.\d+)?\s?[kK])")


def job_function(title: str) -> str | None:
    """The MBA function a job title belongs to, or None if it isn't an MBA-track role."""
    if NOT_MBA_TRACK.search(title) and not MBA_TEXT.search(title):
        return None
    for name, pattern in FUNCTIONS:
        if pattern.search(title):
            return name
    return "Other MBA role" if MBA_TEXT.search(title) else None


def job_level(title: str, mba: bool) -> str:
    t = title.lower()
    if re.search(r"\bintern(ship)?\b|summer associate", t):
        return "MBA Internship" if mba or "mba" in t else "Internship"
    if re.search(r"\b(vp|vice president|director|head of|chief(?! of staff)|svp|evp)\b", t):
        return "Director+"
    if re.search(r"\b(senior|sr\.?|lead|staff|principal|group)\b", t):
        return "Senior"
    if re.search(r"\b(associate|analyst|specialist|coordinator|rotational|program)\b", t) and "manager" not in t:
        return "Associate"
    return "Manager"


def salary_text(text: str) -> str:
    """'$140,000 - $185,000' or '$140k–185k' in a description -> '$140K–$185K'."""
    match = SALARY.search(text or "")
    if not match:
        return ""

    def thousands(value: str) -> int:
        value = value.replace(",", "").replace(" ", "").lower()
        return round(float(value[:-1])) if value.endswith("k") else round(int(value) / 1000)

    low, high = thousands(match.group(1)), thousands(match.group(2))
    if not 20 <= low <= high <= 2000:  # hourly rates and other noise
        return ""
    return f"${low}K–${high}K"


# ---------------------------------------------------------------- where a job is

US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas",
    "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington", "WV": "West Virginia",
    "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia",
}
US_CITIES = ("san francisco", "new york", "nyc", "seattle", "austin", "boston", "chicago", "los angeles",
             "denver", "atlanta", "washington dc", "washington, d.c", "miami", "palo alto", "mountain view",
             "menlo park", "san jose", "san mateo", "oakland", "brooklyn", "philadelphia", "pittsburgh", "dallas",
             "houston", "salt lake", "phoenix", "portland", "minneapolis", "detroit", "nashville", "raleigh",
             "rochester", "bay area", "silicon valley", "hawthorne", "costa mesa", "redmond", "bellevue")
US_PATTERN = re.compile(r"united states|\bU\.?S\.?A?\b|\bAmerica\b|"
                        + r"|".join(re.escape(state) for state in US_STATES.values())
                        + r"|,\s*(" + "|".join(US_STATES) + r")\b"
                        + r"|" + r"|".join(re.escape(city) for city in US_CITIES), re.I)


def is_us(location: str) -> bool:
    return bool(US_PATTERN.search(location or ""))


def state_of(location: str) -> str:
    """The US state a location is in, as a two-letter code, or ''."""
    match = re.search(r",\s*(" + "|".join(US_STATES) + r")\b", location or "")
    if match:
        return match.group(1)
    lowered = (location or "").lower()
    for code, name in US_STATES.items():
        if name.lower() in lowered and not (code == "WA" and "washington d" in lowered):
            return code
    for city, code in (("new york", "NY"), ("nyc", "NY"), ("brooklyn", "NY"), ("san francisco", "CA"),
                       ("bay area", "CA"), ("los angeles", "CA"), ("palo alto", "CA"), ("seattle", "WA"),
                       ("boston", "MA"), ("chicago", "IL"), ("austin", "TX"), ("denver", "CO"), ("atlanta", "GA"),
                       ("washington dc", "DC"), ("washington, d.c", "DC"), ("miami", "FL"), ("rochester", "NY")):
        if city in lowered:
            return code
    return ""


# ---------------------------------------------------------------- the sources

def plain_text(markup: str) -> str:
    text = re.sub(r"<(br|/p|/li|/div|/h\d)[^>]*>", "\n", html.unescape(markup or ""), flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return re.sub(r"[ \t\xa0]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()


def parse_time(value) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
        stamp = pd.Timestamp(value)
        return (stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")).to_pydatetime()
    except (ValueError, TypeError, OverflowError):
        return None


def wanted(title: str, location: str) -> bool:
    """Cheap check before a posting's description is processed: an MBA-track title in the US."""
    return job_function(title or "") is not None and is_us(location)


def job(employer: Employer, source: str, ident, title: str, location: str, posted, url: str, department: str = "",
        description: str = "", remote: bool = False, salary: str = "") -> dict:
    return {"id": f"{employer.ats}:{employer.token}:{ident}", "title": " ".join(title.split()),
            "company": employer.name, "industry": employer.industry, "location": " ".join((location or "").split()),
            "remote": bool(remote or re.search(r"\bremote\b", location or "", re.I)), "posted": parse_time(posted),
            "url": url, "source": source, "department": department or "", "description": description,
            "salary": salary or salary_text(description)}


_THREAD = threading.local()


def http() -> requests.Session:
    """This thread's HTTP session, which keeps its connections open between requests. Opening an HTTPS connection
    costs far more CPU than a request on an open one: it loads the whole certificate bundle, which with OpenSSL 3
    takes most of a second, and several seconds when many threads do it at once."""
    if not hasattr(_THREAD, "session"):
        _THREAD.session = requests.Session()
    return _THREAD.session


def fetch_greenhouse(employer: Employer) -> list[dict]:
    light = employer.token in LIGHT_BOARDS
    resp = http().get(f"https://boards-api.greenhouse.io/v1/boards/{employer.token}/jobs",
                      params=None if light else {"content": "true"}, headers=HEADERS, timeout=TIMEOUT)
    resp.raise_for_status()
    items = [item for item in resp.json().get("jobs", [])
             if wanted(item.get("title", ""), (item.get("location") or {}).get("name", ""))]
    details = greenhouse_details(employer.token, [item["id"] for item in items]) if light else {}
    jobs = []
    for item in items:
        departments = ", ".join(d.get("name", "") for d in item.get("departments") or [])
        description = details.get(item["id"], "") if light else plain_text(item.get("content", ""))
        jobs.append(job(employer, "Greenhouse", item["id"], item.get("title", ""),
                        (item.get("location") or {}).get("name", ""),
                        item.get("first_published") or item.get("updated_at"), item.get("absolute_url", ""),
                        departments, description))
    return jobs


def greenhouse_details(token: str, ids: list) -> dict:
    """Descriptions of postings on a board listed without them: one request each, remembered between refreshes."""
    known = DETAILS.setdefault(token, {})

    def fetch(ident):
        if ident not in known:
            try:
                resp = http().get(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs/{ident}",
                                  headers=HEADERS, timeout=TIMEOUT)
                resp.raise_for_status()
                known[ident] = plain_text(resp.json().get("content", ""))
            except (requests.RequestException, ValueError):  # keep the job without a description; retry next time
                return ident, ""
        return ident, known[ident]

    with futures.ThreadPoolExecutor(max_workers=8) as pool:
        descriptions = dict(pool.map(fetch, ids))
    DETAILS[token] = {ident: text for ident, text in known.items() if ident in descriptions}  # drop closed postings
    return descriptions


def fetch_lever(employer: Employer) -> list[dict]:
    resp = http().get(f"https://api.lever.co/v0/postings/{employer.token}", params={"mode": "json"},
                      headers=HEADERS, timeout=TIMEOUT)
    resp.raise_for_status()
    jobs = []
    for item in resp.json():
        categories = item.get("categories") or {}
        location = categories.get("location") or ", ".join(categories.get("allLocations") or [])
        if item.get("country") == "US" and not is_us(location):
            location = f"{location}, United States".strip(", ")
        if not wanted(item.get("text", ""), location):
            continue
        lists = " ".join(plain_text(part.get("content", "")) for part in item.get("lists") or [])
        description = "\n".join(filter(None, [item.get("descriptionPlain", ""), lists, item.get("additionalPlain", "")]))
        pay = item.get("salaryRange") or {}
        salary = (f"${round(pay['min'] / 1000)}K–${round(pay['max'] / 1000)}K"
                  if pay.get("min") and pay.get("max") and pay.get("interval", "").startswith("per-year") else "")
        jobs.append(job(employer, "Lever", item["id"], item.get("text", ""), location, item.get("createdAt"),
                        item.get("hostedUrl", ""), categories.get("department") or categories.get("team") or "",
                        description, item.get("workplaceType") == "remote", salary))
    return jobs


def fetch_ashby(employer: Employer) -> list[dict]:
    resp = http().get(f"https://api.ashbyhq.com/posting-api/job-board/{employer.token}",
                      params={"includeCompensation": "true"}, headers=HEADERS, timeout=TIMEOUT)
    resp.raise_for_status()
    jobs = []
    for item in resp.json().get("jobs", []):
        if item.get("isListed") is False:
            continue
        location = item.get("location", "")
        country = (((item.get("address") or {}).get("postalAddress") or {}).get("addressCountry") or "")
        if country in ("United States", "USA", "US") and not is_us(location):
            location = f"{location}, United States".strip(", ")
        if not wanted(item.get("title", ""), location):
            continue
        pay = ((item.get("compensation") or {}).get("compensationTierSummary") or "")
        jobs.append(job(employer, "Ashby", item["id"], item.get("title", ""), location, item.get("publishedAt"),
                        item.get("jobUrl", ""), item.get("department") or item.get("team") or "",
                        item.get("descriptionPlain", ""), bool(item.get("isRemote")), salary_text(pay)))
    return jobs


def fetch_amazon(employer: Employer, pages: int = 4) -> list[dict]:
    jobs = []
    for page in range(pages):
        resp = http().get("https://www.amazon.jobs/en/search.json", headers=HEADERS, timeout=TIMEOUT, params={
            "base_query": "MBA", "sort": "recent", "result_limit": 100, "offset": page * 100,
            "normalized_country_code[]": "USA"})
        resp.raise_for_status()
        batch = resp.json().get("jobs", [])
        for item in batch:
            description = "\n".join(plain_text(item.get(key, "")) for key in
                                    ("description", "basic_qualifications", "preferred_qualifications"))
            posted = pd.to_datetime(" ".join(item.get("posted_date", "").split()), format="%B %d, %Y", errors="coerce")
            jobs.append(job(employer, "Amazon Jobs", item.get("id_icims") or item.get("id"), item.get("title", ""),
                            item.get("normalized_location") or item.get("location", ""),
                            None if pd.isna(posted) else posted + pd.Timedelta(hours=12),
                            "https://www.amazon.jobs" + item.get("job_path", ""), item.get("job_category", ""),
                            description))
        if len(batch) < 100:
            break
    return jobs


JSEARCH_QUERIES = ("MBA product manager", "MBA strategy and operations", "MBA consultant",
                   "MBA brand manager", "MBA corporate finance", "post-MBA associate")


def fetch_jsearch(api_key: str) -> list[dict]:
    """LinkedIn, Indeed, Glassdoor and ZipRecruiter listings via JSearch (Google for Jobs), past week, US."""
    jobs = []
    for query in JSEARCH_QUERIES:
        resp = http().get("https://jsearch.p.rapidapi.com/search", timeout=TIMEOUT, headers={
            "X-RapidAPI-Key": api_key, "X-RapidAPI-Host": "jsearch.p.rapidapi.com"}, params={
            "query": f"{query} in United States", "page": 1, "num_pages": 1, "date_posted": "week", "country": "us"})
        resp.raise_for_status()
        for item in resp.json().get("data", []):
            company = item.get("employer_name") or "Unknown"
            employer = Employer(company, "jsearch", "jsearch", "Other")
            place = ", ".join(filter(None, [item.get("job_city"), item.get("job_state")])) or item.get("job_country", "")
            low, high = item.get("job_min_salary"), item.get("job_max_salary")
            salary = (f"${round(low / 1000)}K–${round(high / 1000)}K"
                      if low and high and (item.get("job_salary_period") or "").upper() == "YEAR" else "")
            jobs.append(job(employer, item.get("job_publisher") or "JSearch", item.get("job_id", ""),
                            item.get("job_title", ""), place, item.get("job_posted_at_datetime_utc"),
                            item.get("job_apply_link", ""), "", item.get("job_description", ""),
                            bool(item.get("job_is_remote")), salary))
    return jobs


FETCHERS = {"greenhouse": fetch_greenhouse, "lever": fetch_lever, "ashby": fetch_ashby, "amazon": fetch_amazon}


def fetch_all(include_jsearch: bool = True) -> tuple[pd.DataFrame, dict]:
    """Every MBA-track US job from every source, scored, newest first; plus a per-source status report."""
    status, rows = {}, []
    tasks = {employer.name: (FETCHERS[employer.ats], employer) for employer in EMPLOYERS}
    if include_jsearch and jsearch_key():
        tasks["LinkedIn / Indeed (JSearch)"] = (lambda _: fetch_jsearch(jsearch_key()), None)
    with futures.ThreadPoolExecutor(max_workers=16) as pool:
        running = {pool.submit(fetch, employer): name for name, (fetch, employer) in tasks.items()}
        for done in futures.as_completed(running):
            name = running[done]
            try:
                found = done.result()
                rows.extend(found)
                status[name] = f"{len(found)} postings"
            except Exception as err:  # one board being down shouldn't empty the feed
                status[name] = f"failed ({type(err).__name__})"
    return sponsorship.check(prepare(rows)), status  # the AI reads the visa wording the rules found


# ---------------------------------------------------------------- MBA filter and score

def prepare(rows: list[dict]) -> pd.DataFrame:
    """Keep US MBA-track jobs, classify them, score their MBA fit and find what they say about visas."""
    frame = pd.DataFrame(rows, columns=COLUMNS[:12])
    if frame.empty:
        return pd.DataFrame(columns=COLUMNS)
    frame = frame[frame["location"].map(is_us) | (frame["source"] == "Amazon Jobs")]
    # one row per role: an opening posted in several cities becomes "Seattle, WA +2 more"
    copies = frame.groupby(["company", "title"])["location"].transform("count")
    frame = frame.drop_duplicates(subset=["company", "title"]).copy()
    frame["location"] = [place if n == 1 else f"{place} +{n - 1} more"
                         for place, n in zip(frame["location"], copies[frame.index])]
    frame["mba_mentioned"] = (frame["title"] + " " + frame["description"].fillna("")).str.contains(MBA_TEXT)
    frame["function"] = frame["title"].map(job_function)
    frame = frame[frame["function"].notna()].copy()
    frame["level"] = [job_level(t, m) for t, m in zip(frame["title"], frame["mba_mentioned"])]
    frame = frame[frame["level"] != "Internship"].copy()  # undergraduate internships
    frame["posted"] = pd.to_datetime(frame["posted"], utc=True)
    scores, reasons = zip(*(fit_score(row) for row in frame.itertuples())) if len(frame) else ((), ())
    frame["score"], frame["why"] = list(scores), list(reasons)
    # Read the visa wording before the cut below: it's usually near the end of a posting
    frame["visa_text"] = frame["description"].fillna("").map(sponsorship.extract)
    verdicts = [sponsorship.rules_verdict(text) for text in frame["visa_text"]]
    frame["visa_posting"], frame["visa_quote"] = [v for v, _ in verdicts], [q for _, q in verdicts]
    frame["description"] = frame["description"].fillna("").str.slice(0, 1500)
    return frame.sort_values(["posted", "score"], ascending=False, na_position="last").reset_index(drop=True)[COLUMNS]


def fit_score(row) -> tuple[int, str]:
    """How well a job fits an MBA candidate, 0-10, and why."""
    score, why = 0, []
    if row.mba_mentioned:
        score += 3
        why.append("asks for an MBA")
    if row.level == "MBA Internship":
        score += 2
        why.append("MBA internship")
    if row.function in CORE_FUNCTIONS:
        score += 2
        why.append(f"core MBA function ({row.function})")
    else:
        score += 1
    score += {"Manager": 2, "Associate": 2, "Senior": 1, "Director+": -1}.get(row.level, 0)
    if row.level in ("Manager", "Associate"):
        why.append("post-MBA level")
    if row.level == "Director+":
        why.append("senior leadership role")
    if pd.notna(row.posted) and row.posted >= pd.Timestamp.now(tz="UTC") - timedelta(days=3):
        score += 1
        why.append("posted in the last 3 days")
    return max(0, min(score, 10)), "; ".join(why)


def load_snapshot() -> pd.DataFrame:
    if not SNAPSHOT_FILE.exists():
        return pd.DataFrame(columns=COLUMNS)
    frame = pd.read_json(SNAPSHOT_FILE, orient="records", compression="gzip")
    frame["posted"] = pd.to_datetime(frame["posted"], utc=True, unit="ms" if frame["posted"].dtype != object else None)
    for column, default in VISA_DEFAULTS.items():  # a snapshot saved before the sponsorship check
        frame[column] = frame[column].fillna(default) if column in frame else default
    return frame


def save_snapshot(frame: pd.DataFrame) -> None:
    """Writes the new snapshot next to the old one, then swaps it in: no one ever reads a half-written file, even
    if the refresh is stopped while it writes, or two refreshes save at once."""
    DATA_DIR.mkdir(exist_ok=True)
    partial = SNAPSHOT_FILE.with_name(f".{SNAPSHOT_FILE.name}.{os.getpid()}.partial")
    try:
        frame.to_json(partial, orient="records", compression="gzip", date_format="iso")
        partial.replace(SNAPSHOT_FILE)
    finally:
        partial.unlink(missing_ok=True)  # left over only if writing or swapping it in failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--snapshot", action="store_true", help="save data/jobs_snapshot.json.gz")
    args = parser.parse_args()
    load_settings()  # the OpenAI key, for the sponsorship check
    started = datetime.now()
    jobs, report = fetch_all()
    print(json.dumps(report, indent=1, sort_keys=True))
    week = jobs[jobs["posted"] >= pd.Timestamp.now(tz="UTC") - timedelta(days=7)]
    print(f"{len(jobs)} MBA-track US jobs ({len(week)} posted this week) in {datetime.now() - started}")
    print(jobs["function"].value_counts().to_string())
    print(jobs["level"].value_counts().to_string())
    print(f"MBA mentioned: {jobs['mba_mentioned'].sum()}, salary listed: {(jobs['salary'] != '').sum()}")
    print(f"Sponsorship wording: {jobs['visa_posting'].value_counts().to_dict()}; AI check: {sponsorship.last_run}")
    print(week.sort_values("score", ascending=False).head(25)[["company", "title", "location", "level", "score"]]
          .to_string())
    if args.snapshot:
        save_snapshot(jobs)
        print(f"Saved {SNAPSHOT_FILE}")
