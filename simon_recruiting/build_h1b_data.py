"""Build data/h1b_employers.csv.gz from USCIS's H-1B Employer Data Hub files.

USCIS publishes one CSV per fiscal year with every employer's H-1B petition decisions:
https://www.uscis.gov/tools/reports-and-studies/h-1b-employer-data-hub/h-1b-employer-data-hub-files

These are the same government records sites like myvisajobs.com build on. The app uses the latest
four complete years (FY2019-FY2022). USCIS's FY2023 file only covers part of that year (about a
quarter of the usual approvals), so it would make every employer look like it stopped sponsoring.

    python build_h1b_data.py            # download (cached in .uscis_cache/) and build
    python build_h1b_data.py --refresh  # download the files again
"""
import argparse
import io
import re
from pathlib import Path

import pandas as pd
import requests

APP_DIR = Path(__file__).resolve().parent
OUT_FILE = APP_DIR / "data" / "h1b_employers.csv.gz"
CACHE_DIR = APP_DIR / ".uscis_cache"
YEARS = (2019, 2020, 2021, 2022)
URL = "https://www.uscis.gov/sites/default/files/document/data/h1b_datahubexport-{year}.csv"
COUNTS = ["initial_approvals", "initial_denials", "continuing_approvals", "continuing_denials"]

LEGAL_SUFFIXES = {"INC", "INCORPORATED", "LLC", "L L C", "CORP", "CORPORATION", "CO", "COMPANY", "LTD", "LIMITED",
                  "LP", "LLP", "PLC", "PLLC", "PC", "NA", "N A", "DBA"}


def employer_key(name: str) -> str:
    """'Amazon.com Services, LLC' -> 'AMAZON COM SERVICES': upper case, no punctuation or legal suffix."""
    text = str(name or "").upper().replace("&", " AND ")
    text = re.sub(r"[^A-Z0-9 ]+", " ", text)
    words = text.split()
    if words and words[0] == "THE":
        words = words[1:]
    # strip legal suffixes, and the "AND" they leave behind ("Goldman Sachs & Co" -> "GOLDMAN SACHS")
    while len(words) > 1 and (words[-1] in LEGAL_SUFFIXES | {"AND"} or " ".join(words[-2:]) in LEGAL_SUFFIXES):
        words = words[:-2] if " ".join(words[-2:]) in LEGAL_SUFFIXES else words[:-1]
    return " ".join(words)


def download(year: int, refresh: bool = False) -> pd.DataFrame:
    CACHE_DIR.mkdir(exist_ok=True)
    path = CACHE_DIR / f"h1b_datahubexport-{year}.csv"
    if refresh or not path.exists():
        print(f"Downloading FY{year}…")
        resp = requests.get(URL.format(year=year), timeout=120,
                            headers={"User-Agent": "Mozilla/5.0 (compatible; SimonCareerHub/1.0; class project)"})
        resp.raise_for_status()
        path.write_bytes(resp.content)
    frame = pd.read_csv(io.BytesIO(path.read_bytes()), dtype=str)
    # FY2019 says "Initial Approvals", later years "Initial Approval"
    frame.columns = [re.sub(r"s$", "", c.strip()).lower().replace(" ", "_") for c in frame.columns]
    frame = frame.rename(columns={"initial_approval": "initial_approvals", "initial_denial": "initial_denials",
                                  "continuing_approval": "continuing_approvals",
                                  "continuing_denial": "continuing_denials", "fiscal_year": "fiscal_year"})
    for column in COUNTS:
        frame[column] = pd.to_numeric(frame[column].str.replace(",", ""), errors="coerce").fillna(0).astype(int)
    frame["fiscal_year"] = year
    return frame


def build(refresh: bool = False) -> pd.DataFrame:
    raw = pd.concat([download(year, refresh) for year in YEARS], ignore_index=True)
    raw = raw[raw["employer"].notna() & (raw["employer"].str.strip() != "")]
    raw["key"] = raw["employer"].map(employer_key)
    raw["naics"] = raw["naics"].fillna("").str[:2]
    raw["approvals"] = raw["initial_approvals"] + raw["continuing_approvals"]
    for column in ("naics", "state", "city"):
        raw[column] = raw[column].replace("", pd.NA)

    # one row per employer per year; name, place and industry from the employer's biggest filing location
    # (first() skips missing values, so a blank state falls back to the next-biggest location)
    raw = raw.sort_values("approvals", ascending=False, kind="stable")
    grouped = raw.groupby(["key", "fiscal_year"], sort=False)
    out = grouped[COUNTS].sum().join(grouped[["employer", "naics", "state", "city"]].first()).reset_index()
    out = out[["employer", "key", "fiscal_year", *COUNTS, "naics", "state", "city"]]
    OUT_FILE.parent.mkdir(exist_ok=True)
    out.to_csv(OUT_FILE, index=False, compression="gzip")
    print(f"Wrote {len(out):,} employer-years ({out['key'].nunique():,} employers) to {OUT_FILE}")
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--refresh", action="store_true", help="download the USCIS files again")
    build(parser.parse_args().refresh)
