"""H-1B sponsorship lookups over data/h1b_employers.csv.gz (USCIS H-1B Employer Data Hub, FY2019-FY2022).

USCIS counts petitions it decided in each fiscal year (FY2022 = Oct 2021 to Sep 2022):
- initial: new employment, usually a first H-1B, e.g. after OPT. This is the number that matters most
  to a student looking for a sponsor.
- continuing: extensions and changes for people already on an H-1B with that employer.
"""
from functools import lru_cache

import pandas as pd

from build_h1b_data import employer_key
from companies import EMPLOYERS, Employer
from config import H1B_FILE

LATEST_YEAR = 2022
YEARS = (2019, 2020, 2021, 2022)

NAICS = {  # two-digit NAICS sectors USCIS records for each employer
    "11": "Agriculture", "21": "Mining & Energy", "22": "Utilities", "23": "Construction",
    "31": "Manufacturing", "32": "Manufacturing", "33": "Manufacturing", "42": "Wholesale Trade",
    "44": "Retail", "45": "Retail", "48": "Transportation & Logistics", "49": "Transportation & Logistics",
    "51": "Tech, Media & Telecom", "52": "Finance & Insurance", "53": "Real Estate",
    "54": "Professional & Technical Services", "55": "Corporate HQs", "56": "Administrative Services",
    "61": "Education", "62": "Healthcare", "71": "Arts & Entertainment", "72": "Hospitality",
    "81": "Other Services", "92": "Public Administration",
}


@lru_cache(maxsize=1)
def load() -> pd.DataFrame:
    frame = pd.read_csv(H1B_FILE, dtype={"naics": str, "state": str, "city": str})
    frame["naics"] = frame["naics"].fillna("").str[:2]
    frame["industry"] = frame["naics"].map(NAICS).fillna("Other")
    frame["approvals"] = frame["initial_approvals"] + frame["continuing_approvals"]
    frame["denials"] = frame["initial_denials"] + frame["continuing_denials"]
    return frame


@lru_cache(maxsize=1)
def _keys_by_first_word() -> dict[str, list[str]]:
    index: dict[str, list[str]] = {}
    for key in load()["key"].drop_duplicates():
        index.setdefault(key.split(" ", 1)[0], []).append(key)
    return index


def keys_for(patterns: tuple[str, ...]) -> list[str]:
    """Employer keys matching companies.py patterns: 'STRIPE' = starts with STRIPE, '=TOAST' = exactly TOAST."""
    matched = set()
    for pattern in patterns:
        exact = pattern.startswith("=")
        pattern = pattern.lstrip("=")
        for key in _keys_by_first_word().get(pattern.split(" ", 1)[0], []):
            if key == pattern or (not exact and key.startswith(pattern + " ")):
                matched.add(key)
    return sorted(matched)


def find_keys(name: str, limit: int = 8) -> list[str]:
    """Employer keys for a free-text company name, biggest sponsors first."""
    employer = next((e for e in EMPLOYERS if employer_key(e.name) == employer_key(name)), None)
    if employer and employer.h1b:
        return keys_for(employer.h1b)
    query = employer_key(name)
    if len(query) < 2:
        return []
    totals = _totals()
    keys = totals.index.to_series()
    longer = keys.str.startswith(query + " ")
    if (keys == query).any():
        # "Bain & Company" is BAIN: keep its own offices ("BAIN AND COMPANY DC") but not BAIN CAPITAL
        rest = keys.str.slice(len(query) + 1).str.split(" ").str[0]
        hits = totals[(keys == query) | (longer & rest.isin(SAME_COMPANY_WORDS))]
    else:
        hits = totals[longer]
    if hits.empty and len(query) >= 4:
        hits = totals[keys.str.contains(query, regex=False)]
    if hits.empty and len(query) >= 4:
        # a misspelled name ("Mckinsy"): compare it with the same number of leading words of each employer
        # name, and keep only the closest spelling (so MCKINSTRY doesn't ride along with MCKINSEY)
        from rapidfuzz import fuzz, process
        words = len(query.split())
        heads = {key: " ".join(key.split()[:words]) for key in keys if len(key) >= 4}
        found = process.extract(query, heads, scorer=fuzz.ratio, limit=limit * 3, score_cutoff=85)
        best = max((score for _, score, _ in found), default=0)
        hits = totals[[key for _, score, key in found if score >= best - 1]]
    return hits.sort_values(ascending=False).head(limit).index.tolist()


SAME_COMPANY_WORDS = {"AND", "SERVICES", "SERVICE", "BANK", "USA", "US", "AMERICA", "AMERICAS", "NORTH", "HOLDINGS",
                      "GLOBAL", "INTERNATIONAL", "TECHNOLOGIES", "TECHNOLOGY", "CONSULTING", "DIGITAL", "OF"}


@lru_cache(maxsize=1)
def _totals() -> pd.Series:
    return load().groupby("key")["approvals"].sum()


def history(keys: list[str]) -> pd.DataFrame:
    """Approvals and denials per fiscal year, summed over the given employer keys (every year present)."""
    rows = load()[load()["key"].isin(keys)]
    table = rows.groupby("fiscal_year")[["initial_approvals", "initial_denials", "continuing_approvals",
                                         "continuing_denials", "approvals", "denials"]].sum()
    table = table.reindex(YEARS, fill_value=0)
    decided = table["initial_approvals"] + table["initial_denials"]
    table["initial_approval_rate"] = (table["initial_approvals"] / decided.where(decided > 0)).round(3)
    return table.reset_index()


def sponsor_profile(name: str) -> dict:
    """What USCIS's records say about one company's H-1B sponsorship, for the app and the copilot."""
    keys = find_keys(name)
    if not keys:
        return {"company": name, "found": False,
                "note": "No H-1B petitions found under this name in FY2019-FY2022. The company may file under "
                        "a different legal name, or may not sponsor."}
    table = history(keys)
    latest = table[table["fiscal_year"] == LATEST_YEAR].iloc[0]
    rows = load()[load()["key"].isin(keys)]
    names = rows.groupby("employer")["approvals"].sum().sort_values(ascending=False).index[:4].tolist()
    biggest = rows.sort_values("approvals", ascending=False).iloc[0]
    return {
        "company": name, "found": True, "uscis_names": names,
        "industry": biggest["industry"], "headquarters": f"{str(biggest['city']).title()}, {biggest['state']}",
        "latest_fiscal_year": LATEST_YEAR,
        "initial_approvals_latest": int(latest["initial_approvals"]),
        "total_approvals_latest": int(latest["approvals"]),
        "initial_approval_rate_latest": None if pd.isna(latest["initial_approval_rate"])
        else float(latest["initial_approval_rate"]),
        "by_year": {int(r.fiscal_year): {"initial_approvals": int(r.initial_approvals),
                                         "continuing_approvals": int(r.continuing_approvals),
                                         "denials": int(r.denials)} for r in table.itertuples()},
    }


@lru_cache(maxsize=1)
def employer_sponsorship() -> pd.DataFrame:
    """For every employer in the jobs feed: FY2022 H-1B approvals, initial approvals and the trend since FY2019."""
    rows = []
    for employer in EMPLOYERS:
        table = history(keys_for(employer.h1b)) if employer.h1b else None
        if table is None:
            continue
        by_year = table.set_index("fiscal_year")
        rows.append({"company": employer.name,
                     "h1b_approvals": int(by_year.at[LATEST_YEAR, "approvals"]),
                     "h1b_initial": int(by_year.at[LATEST_YEAR, "initial_approvals"]),
                     "h1b_trend": [int(by_year.at[year, "approvals"]) for year in YEARS]})
    return pd.DataFrame(rows)


def sponsor_tier(approvals: int) -> str:
    if approvals >= 100:
        return "Frequent sponsor"
    if approvals >= 10:
        return "Regular sponsor"
    if approvals >= 1:
        return "Occasional sponsor"
    return "No recent filings"


def top_sponsors(industry: str = "", state: str = "", year: int = LATEST_YEAR, limit: int = 15) -> pd.DataFrame:
    """The employers with the most initial H-1B approvals (new hires, the ones open to students) in a year."""
    rows = load()[load()["fiscal_year"] == year]
    if industry:
        rows = rows[rows["industry"].str.contains(industry, case=False, regex=False)]
    if state:
        rows = rows[rows["state"] == state.upper()]
    table = (rows.groupby("key").agg(employer=("employer", "first"), industry=("industry", "first"),
                                     state=("state", "first"), initial_approvals=("initial_approvals", "sum"),
                                     initial_denials=("initial_denials", "sum"), approvals=("approvals", "sum"))
             .sort_values("initial_approvals", ascending=False).head(limit).reset_index(drop=True))
    return table


def national_trend() -> pd.DataFrame:
    """All employers, per fiscal year: initial and continuing approvals, and the initial denial rate."""
    table = load().groupby("fiscal_year")[["initial_approvals", "initial_denials", "continuing_approvals"]].sum()
    table["initial_denial_rate"] = table["initial_denials"] / (table["initial_approvals"] + table["initial_denials"])
    return table.reset_index()


def industry_trend(industries: list[str]) -> pd.DataFrame:
    rows = load()[load()["industry"].isin(industries)]
    return rows.groupby(["fiscal_year", "industry"])["initial_approvals"].sum().reset_index()


def employer_for(name: str) -> Employer | None:
    return next((e for e in EMPLOYERS if e.name == name), None)
