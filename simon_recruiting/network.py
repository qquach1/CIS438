"""The student's network: their LinkedIn connections and the people the email router meets, matched to companies,
so a job card can say "You know 2 people at Stripe".

LinkedIn offers no way for an app like this one to read a member's connections: its Connections API is open only
to approved LinkedIn partners, and its data-portability API only to members in the EU, EEA and Switzerland. So
connections come from LinkedIn's own export (Settings & Privacy -> Data privacy -> Get a copy of your data ->
Connections), which arrives as a ZIP holding Connections.csv. Either file can be uploaded; only Connections.csv
is read, and the email addresses in it aren't kept.

Companies are matched by name the way the tracker matches emails to applications: "Amazon Web Services" and
"Amazon.com Services LLC" both count as Amazon, but "Metabase" doesn't count as Meta.
"""
import csv
import io
import json
import re
import unicodedata
import zipfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath

import pandas as pd

from build_h1b_data import employer_key
from config import DEMO_NETWORK_FILE

MAX_CSV_BYTES = 20 * 1024 * 1024  # LinkedIn allows 30,000 connections: a few MB of CSV
FOLLOW_UP_DAYS = 7  # a week without a reply: time for one polite follow-up
# Names some employers go by that don't start with the name they post jobs under
ALIASES = {"AWS": "AMAZON", "MAPLEBEAR": "INSTACART", "SPACE EXPLORATION TECHNOLOGIES": "SPACEX",
           "SOCIAL FINANCE": "SOFI", "FACEBOOK": "META"}
CREDENTIALS = {"MBA", "CFA", "CPA", "PMP", "PHD", "MD", "JD", "JR", "SR", "II", "III", "IV", "CSM"}


# ---------------------------------------------------------------- telling people and companies apart

def company_key(name) -> str:
    """'Amazon Web Services, Inc.' -> 'AMAZON WEB SERVICES', and 'AWS' -> 'AMAZON'."""
    key = employer_key(name)
    for alias, real in ALIASES.items():
        if key == alias or key.startswith(alias + " "):
            return real + key[len(alias):]
    return key


def same_company(a: str, b: str) -> bool:
    """Two company keys for one employer: the same, or one is the other plus more words ('AMAZON WEB SERVICES')."""
    return bool(a) and bool(b) and (a == b or a.startswith(b + " ") or b.startswith(a + " "))


def person_key(name) -> str:
    """'José Núñez, MBA' -> 'JOSE NUNEZ': upper case, without accents, punctuation or credentials."""
    base = str(name or "").split(",")[0]
    plain = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode()
    words = [word for word in re.sub(r"[^A-Za-z ]+", " ", plain).upper().split() if word not in CREDENTIALS]
    return " ".join(words) or " ".join(base.casefold().split())  # names in other scripts stay as written


def same_person(a: str, b: str) -> bool:
    """Two person keys for one person: the same full name (middle names aside), or a first name alone that matches
    the other's ('PRIYA' and 'PRIYA SHAH'), as when an email is signed with a first name."""
    a_words, b_words = a.split(), b.split()
    if not a_words or not b_words:
        return False
    if len(a_words) == 1 or len(b_words) == 1:
        return a_words[0] == b_words[0]
    return a_words[0] == b_words[0] and a_words[-1] == b_words[-1]


def find_person(contacts: pd.DataFrame, name: str, company: str = "", email: str = "") -> dict | None:
    """The contact someone is: the same name at the same company (or where either company isn't known), the one
    with the same email address if several match."""
    key, firm, email = person_key(name), company_key(company), (email or "").lower()
    if contacts.empty or not key:
        return None
    candidates = []
    for row in contacts.itertuples():
        if not same_person(key, person_key(row.name)):
            continue
        theirs = [k for k in (company_key(row.company), company_key(row.regarding)) if k]
        if firm and theirs and not any(same_company(firm, k) for k in theirs):
            continue
        candidates.append(row)
    if not candidates:
        return None
    best = next((row for row in candidates if email and (row.email or "").lower() == email), None)
    best = best or next((row for row in candidates if person_key(row.name) == key), candidates[0])
    return contacts.loc[best.Index].to_dict()


class Network:
    """The student's contacts, indexed by company, to answer "who do I know at Stripe?" quickly for every job."""

    def __init__(self, contacts: pd.DataFrame):
        self.contacts = contacts.reset_index(drop=True)
        self._by_word = defaultdict(list)  # a company key's first word -> [(key, row, works there)]
        for row, (company, regarding) in enumerate(zip(self.contacts.get("company", []),
                                                        self.contacts.get("regarding", []))):
            for name, works_there in ((company, True), (regarding, False)):
                key = company_key(name)
                if key:
                    self._by_word[key.split()[0]].append((key, row, works_there))

    def __len__(self) -> int:
        return len(self.contacts)

    def at(self, company: str) -> tuple[list[dict], list[dict]]:
        """(people who work at the company, people who wrote to the student about it, like a headhunter)."""
        key = company_key(company)
        if not key:
            return [], []
        works, about = {}, {}
        for other, row, works_there in self._by_word.get(key.split()[0], ()):
            if same_company(key, other):
                (works if works_there else about)[row] = True
        people = lambda rows: [self.contacts.iloc[row].to_dict() for row in rows]  # noqa: E731
        return people(works), people(row for row in about if row not in works)

    def count(self, company: str) -> int:
        works, about = self.at(company)
        return len(works) + len(about)


def known_chip_text(company: str, works: list[dict], about: list[dict]) -> tuple[str, str]:
    """A job card's line about the people the student knows there, and its tooltip naming them."""
    if works:
        text = f"You know {len(works)} {'person' if len(works) == 1 else 'people'} at {company}"
    elif about:
        text = f"A recruiter wrote to you about {company}"
    else:
        return "", ""
    tip = "\n".join(describe(person) for person in works + about)
    return text, tip


def describe(person: dict) -> str:
    """'Taylor Brooks · Senior Product Manager at Amazon (Simon alum)'."""
    role = " at ".join(part for part in (person.get("title", ""), person.get("company", "")) if part)
    extra = [part for part in (person.get("relationship", ""),) if part]
    if person.get("regarding") and not same_company(company_key(person["regarding"]), company_key(person["company"])):
        extra.append(f"wrote to you about {person['regarding']}")
    return f"{person['name']}{' · ' + role if role else ''}{' (' + '; '.join(extra) + ')' if extra else ''}"


# ---------------------------------------------------------------- what to do next with each contact

def next_steps(contacts: pd.DataFrame, touches: pd.DataFrame) -> dict[int, tuple[str, bool]]:
    """Contact id -> (what to do next, whether it's due now) for every contact on the coffee-chat board."""
    now = pd.Timestamp.now(tz="UTC")
    latest = touches.groupby(["contact_id", "kind"])["happened_on"].max() if not touches.empty else pd.Series(
        dtype="datetime64[ns, UTC]")

    def last(contact_id: int, *kinds: str):
        times = [latest.get((contact_id, kind)) for kind in kinds]
        times = [t for t in times if t is not None and pd.notna(t)]
        return max(times) if times else None

    steps = {}
    for contact in contacts[contacts["stage"].fillna("") != ""].itertuples():
        days = (now - contact.last_touch).days if pd.notna(contact.last_touch) else None
        thanked, owed = last(contact.id, "thank_you"), last(contact.id, "chat", "referral")
        thanks_due = owed is not None and (thanked is None or thanked < owed)
        if contact.stage == "To reach out":
            steps[contact.id] = ("Ask for a 15-minute chat", False)
        elif contact.stage == "Reached out":
            overdue = days is not None and days >= FOLLOW_UP_DAYS
            steps[contact.id] = ((f"No reply in {days} days: follow up once", True) if overdue
                                 else ("Waiting for a reply", False))
        elif thanks_due:
            steps[contact.id] = (("Thank them for the referral" if contact.stage == "Referred"
                                  else "Send a thank-you note"), True)
        elif contact.next_step:
            steps[contact.id] = (contact.next_step, False)
        elif contact.stage == "In touch":
            steps[contact.id] = (("Thank them after each round" if contact.relationship == "Recruiter"
                                  else "Reply and set a time to talk"), False)
        elif contact.stage == "Chatted":
            steps[contact.id] = ("Keep them posted on your search", False)
        else:
            steps[contact.id] = ("Tell them how it goes", False)
    return steps


# ---------------------------------------------------------------- LinkedIn's export

def read_linkedin_export(data: bytes) -> list[dict]:
    """The connections in LinkedIn's Connections.csv, or in the ZIP LinkedIn sends with your data (only its
    Connections.csv is read). Email addresses in the file aren't kept. Raises ValueError for anything else."""
    if data[:4] == b"PK\x03\x04":
        data = connections_from_zip(data)
    text = decode(data)
    header = re.search(r'^﻿?"?First Name"?\s*,', text, re.M | re.I)  # LinkedIn puts a few lines of notes first
    if not header:
        raise ValueError("That isn't LinkedIn's Connections.csv: it has no First Name column.")
    people = []
    for row in csv.DictReader(io.StringIO(text[header.start():].lstrip("﻿"))):
        row = {str(key or "").strip().lower(): value.strip() for key, value in row.items() if isinstance(value, str)}
        name = " ".join(part for part in (row.get("first name", ""), row.get("last name", "")) if part)
        if name:
            people.append({"name": name, "company": row.get("company", ""), "title": row.get("position", ""),
                           "profile_url": profile_url(row.get("url", "")),
                           "connected_on": connected_on(row.get("connected on", ""))})
    if not people:
        raise ValueError("That Connections.csv has no connections in it.")
    return people


def connections_from_zip(data: bytes) -> bytes:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            member = next((m for m in archive.infolist()
                           if PurePosixPath(m.filename).name.lower() == "connections.csv"), None)
            if member is None:
                raise ValueError("That ZIP has no Connections.csv. When you ask LinkedIn for your data, include "
                                 "Connections.")
            if member.file_size > MAX_CSV_BYTES:
                raise ValueError("The Connections.csv in that ZIP is too large to be LinkedIn's.")
            return archive.read(member)  # reads at most the size the ZIP declares
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError) as err:  # damaged or encrypted
        raise ValueError("That ZIP file can't be opened.") from err


def decode(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def profile_url(url: str) -> str:
    """A LinkedIn profile link, or nothing: only linkedin.com profile links are kept, so only they become links."""
    url = re.sub(r"^http://", "https://", (url or "").strip(), flags=re.I)
    return url if re.fullmatch(r"https://([a-z]{2,3}\.)?linkedin\.com/in/[^\s\"'<>]+", url, re.I) else ""


def connected_on(text: str) -> str:
    """LinkedIn's '04 Dec 2025' (older exports: '12/4/25') as '2025-12-04'."""
    for pattern in ("%d %b %Y", "%m/%d/%y", "%m/%d/%Y", "%Y-%m-%d", "%b %d, %Y"):
        try:
            return datetime.strptime((text or "").strip(), pattern).date().isoformat()
        except ValueError:
            continue
    return ""


# ---------------------------------------------------------------- the demo

def sample_network() -> list[dict]:
    """Jordan's made-up LinkedIn connections, dated relative to today like the demo inbox. Some carry a history of
    what Jordan has done (a message, a coffee chat), which puts them on the coffee-chat board."""
    now = datetime.now(timezone.utc).replace(microsecond=0)
    people = []
    for item in json.loads(DEMO_NETWORK_FILE.read_text(encoding="utf-8")):
        history = [{"kind": step["kind"], "summary": step["summary"],
                    "when": (now - timedelta(days=step["days_ago"], hours=step.get("hours_ago", 0))).isoformat()}
                   for step in item.get("history", [])]
        people.append({"name": item["name"], "company": item.get("company", ""), "title": item.get("title", ""),
                       "relationship": item.get("relationship", ""), "stage": item.get("stage", ""),
                       "connected_on": (now - timedelta(days=item.get("connected_days_ago", 365))).date().isoformat(),
                       "history": history})
    return people


def seed_sample_network(store, workspace: str) -> None:
    """Put Jordan's sample network, with its history, into a demo workspace (a tracker.Tracker)."""
    people = sample_network()
    store.import_contacts(workspace, people, source="sample")
    contacts = store.contacts(workspace)
    ids = dict(zip(contacts["name"], contacts["id"]))
    for person in people:
        contact_id = ids.get(person["name"])
        if contact_id is None:
            continue
        if person["stage"]:
            store.update_contact(workspace, int(contact_id), stage=person["stage"])
        for step in person["history"]:
            store.add_touchpoint(workspace, int(contact_id), step["when"], step["kind"], step["summary"])
