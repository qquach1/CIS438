"""The application tracker's database (SQLite): applications and their timeline, interview prep packs, the student's
network (contacts and what happened with each), and every email triaged.

Everything belongs to a workspace: one per connected inbox, and a throwaway one per demo session.
The AI never writes here directly: email_agent.py decides what an email means, and apply_decision()
turns that decision into a status change, or a logged contact, with plain, predictable code.
"""
import json
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr

import pandas as pd

from build_h1b_data import employer_key
from config import RUNTIME_DIR, TRACKER_DB
from network import company_key, find_person, person_key, same_company

STAGES = ["Saved", "Applied", "Assessment", "Interview", "Offer", "Rejected"]
STAGE_ORDER = {stage: i for i, stage in enumerate(STAGES)}
ACTIVE = ("Applied", "Assessment", "Interview")
CATEGORY_STAGE = {"application_received": "Applied", "assessment": "Assessment", "interview": "Interview",
                  "offer": "Offer", "rejection": "Rejected"}

# The coffee-chat pipeline. A contact with no stage is just a connection, off the board.
NETWORK_STAGES = ["To reach out", "Reached out", "In touch", "Chatted", "Referred"]
NETWORK_ORDER = {stage: i for i, stage in enumerate(NETWORK_STAGES)}
# Things that happen with a contact, and the stage each moves them up to (never back)
TOUCH_KINDS = {"message_sent": "Reached out", "email_received": "In touch", "chat": "Chatted", "thank_you": None,
               "referral": "Referred", "note": None, "moved": None}
CONTACT_FIELDS = ("name", "company", "title", "relationship", "regarding", "email", "profile_url", "connected_on",
                  "stage", "next_step", "notes")

SCHEMA = """
CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT, workspace TEXT NOT NULL, company TEXT NOT NULL, role TEXT DEFAULT '',
    location TEXT DEFAULT '', status TEXT NOT NULL, platform TEXT DEFAULT '', job_url TEXT DEFAULT '',
    applied_on TEXT, last_update TEXT, next_step TEXT DEFAULT '', next_step_date TEXT DEFAULT '',
    created_by TEXT DEFAULT 'email', created_at TEXT);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, workspace TEXT NOT NULL, application_id INTEGER, happened_on TEXT,
    status TEXT, summary TEXT, email_id TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS emails (
    workspace TEXT NOT NULL, email_id TEXT NOT NULL, received TEXT, sender TEXT, subject TEXT, route TEXT,
    category TEXT, reason TEXT, action TEXT, application_id INTEGER, processed_at TEXT,
    PRIMARY KEY (workspace, email_id));
CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY AUTOINCREMENT, workspace TEXT NOT NULL, name TEXT NOT NULL, company TEXT DEFAULT '',
    title TEXT DEFAULT '', relationship TEXT DEFAULT '', regarding TEXT DEFAULT '', email TEXT DEFAULT '',
    profile_url TEXT DEFAULT '', connected_on TEXT DEFAULT '', source TEXT DEFAULT 'manual', stage TEXT DEFAULT '',
    next_step TEXT DEFAULT '', notes TEXT DEFAULT '', last_touch TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS touchpoints (
    id INTEGER PRIMARY KEY AUTOINCREMENT, workspace TEXT NOT NULL, contact_id INTEGER NOT NULL, happened_on TEXT,
    kind TEXT, summary TEXT, email_id TEXT DEFAULT '', application_id INTEGER);
CREATE TABLE IF NOT EXISTS preps (
    workspace TEXT NOT NULL, application_id INTEGER NOT NULL, email_id TEXT DEFAULT '', invited_on TEXT,
    pack TEXT NOT NULL, PRIMARY KEY (workspace, application_id));
CREATE INDEX IF NOT EXISTS applications_workspace ON applications (workspace);
CREATE INDEX IF NOT EXISTS events_workspace ON events (workspace, application_id);
CREATE INDEX IF NOT EXISTS contacts_workspace ON contacts (workspace);
CREATE INDEX IF NOT EXISTS touchpoints_workspace ON touchpoints (workspace, contact_id);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Tracker:
    """One SQLite file shared by all sessions; every query is scoped to a workspace."""

    _lock = threading.Lock()

    def __init__(self, path=TRACKER_DB):
        RUNTIME_DIR.mkdir(exist_ok=True)
        self.path = path
        with self._connect() as db:
            db.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        db.row_factory = sqlite3.Row
        return db

    def _write(self, sql: str, params=()) -> int:
        with self._lock, closing(self._connect()) as db, db:
            return db.execute(sql, params).lastrowid

    def _read(self, sql: str, params=()) -> pd.DataFrame:
        with closing(self._connect()) as db:
            return pd.read_sql_query(sql, db, params=params)

    # ------------------------------------------------------------ reading

    def applications(self, workspace: str) -> pd.DataFrame:
        frame = self._read("SELECT * FROM applications WHERE workspace = ? ORDER BY last_update DESC", (workspace,))
        for column in ("applied_on", "last_update", "created_at"):
            frame[column] = pd.to_datetime(frame[column], utc=True, errors="coerce")
        return frame

    def events(self, workspace: str, application_id: int | None = None) -> pd.DataFrame:
        sql, params = "SELECT * FROM events WHERE workspace = ?", [workspace]
        if application_id is not None:
            sql, params = sql + " AND application_id = ?", params + [application_id]
        frame = self._read(sql + " ORDER BY happened_on", params)
        frame["happened_on"] = pd.to_datetime(frame["happened_on"], utc=True, errors="coerce")
        return frame

    def email_log(self, workspace: str) -> pd.DataFrame:
        frame = self._read("SELECT * FROM emails WHERE workspace = ? ORDER BY received DESC", (workspace,))
        frame["received"] = pd.to_datetime(frame["received"], utc=True, errors="coerce")
        return frame

    def preps(self, workspace: str) -> dict[int, dict]:
        """Each application's interview prep pack, by application id, with when its invitation arrived."""
        rows = self._read("SELECT application_id, email_id, invited_on, pack FROM preps WHERE workspace = ?",
                          (workspace,))
        return {int(row.application_id): {**json.loads(row.pack), "email_id": row.email_id,
                                          "invited_on": row.invited_on} for row in rows.itertuples()}

    def seen_email_ids(self, workspace: str) -> set[str]:
        return set(self._read("SELECT email_id FROM emails WHERE workspace = ?", (workspace,))["email_id"])

    def contacts(self, workspace: str) -> pd.DataFrame:
        frame = self._read("SELECT * FROM contacts WHERE workspace = ? ORDER BY name COLLATE NOCASE", (workspace,))
        for column in ("last_touch", "created_at"):
            frame[column] = pd.to_datetime(frame[column], utc=True, errors="coerce")
        text = [c for c in CONTACT_FIELDS if c in frame]
        frame[text] = frame[text].fillna("")
        return frame

    def touchpoints(self, workspace: str, contact_id: int | None = None) -> pd.DataFrame:
        sql, params = "SELECT * FROM touchpoints WHERE workspace = ?", [workspace]
        if contact_id is not None:
            sql, params = sql + " AND contact_id = ?", params + [contact_id]
        frame = self._read(sql + " ORDER BY happened_on, id", params)
        frame["happened_on"] = pd.to_datetime(frame["happened_on"], utc=True, errors="coerce")
        return frame

    def find_contact(self, workspace: str, name: str, company: str = "", email: str = "") -> dict | None:
        """The contact a name is: the same person (full name, or a first name alone) at the same company."""
        return find_person(self.contacts(workspace), name, company, email)

    # ------------------------------------------------------------ matching an email to an application

    def find_application(self, workspace: str, company: str, role: str = "") -> dict | None:
        """The application an email is about: same company, and the closest role title if there are several."""
        from rapidfuzz import fuzz
        key = employer_key(company)
        if not key:
            return None
        rows = self.applications(workspace)
        if rows.empty:
            return None
        keys = rows["company"].map(employer_key)
        same = rows[(keys == key) | keys.str.startswith(key + " ") | pd.Series([key.startswith(k + " ") for k in keys],
                                                                              index=rows.index)]
        if same.empty:
            return None
        if role:
            scores = same["role"].fillna("").map(lambda r: fuzz.token_set_ratio(r.lower(), role.lower()) if r else 0)
            if scores.max() >= 70:
                return same.loc[scores.idxmax()].to_dict()
            if (same["role"].fillna("") != "").all():
                return None  # a different role at the same company
        open_rows = same[~same["status"].isin(["Rejected", "Offer"])]
        return (open_rows if not open_rows.empty else same).iloc[0].to_dict()

    # ------------------------------------------------------------ writing

    def add_application(self, workspace: str, company: str, role: str, status: str, when: str, *, location: str = "",
                        platform: str = "", job_url: str = "", created_by: str = "email", summary: str = "",
                        email_id: str = "") -> int:
        app_id = self._write(
            "INSERT INTO applications (workspace, company, role, location, status, platform, job_url, applied_on, "
            "last_update, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (workspace, company, role, location, status, platform, job_url,
             when if status != "Saved" else None, when, created_by, utc_now()))
        self.add_event(workspace, app_id, when, status, summary or f"{status}: {role or 'role not stated'}", email_id)
        return app_id

    def add_event(self, workspace: str, application_id: int, when: str, status: str, summary: str,
                  email_id: str = "") -> None:
        self._write("INSERT INTO events (workspace, application_id, happened_on, status, summary, email_id) "
                    "VALUES (?,?,?,?,?,?)", (workspace, application_id, when, status, summary, email_id))

    def set_status(self, workspace: str, application_id: int, status: str, when: str, next_step: str = "",
                   next_step_date: str = "") -> None:
        self._write("UPDATE applications SET status = ?, last_update = ?, next_step = ?, next_step_date = ?, "
                    "applied_on = COALESCE(applied_on, CASE WHEN ? != 'Saved' THEN ? END) "
                    "WHERE id = ? AND workspace = ?",
                    (status, when, next_step, next_step_date, status, when, application_id, workspace))

    def save_prep(self, workspace: str, application_id: int, email_id: str, when: str, pack: dict) -> None:
        """An interview invitation's prep pack, kept with its application: one each. A later invitation's (the
        final round after the first) replaces it; an earlier one's, read late, doesn't."""
        with self._lock, closing(self._connect()) as db, db:
            row = db.execute("SELECT invited_on FROM preps WHERE workspace = ? AND application_id = ?",
                             (workspace, application_id)).fetchone()
            if row is None or (row["invited_on"] or "") <= when:
                db.execute("INSERT OR REPLACE INTO preps VALUES (?,?,?,?,?)",
                           (workspace, application_id, email_id, when, json.dumps(pack)))

    def log_email(self, workspace: str, email: dict, decision: dict, action: str, application_id: int | None) -> None:
        self._write("INSERT OR REPLACE INTO emails VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (workspace, email["id"], email["received"], email["sender"], email["subject"],
                     decision.get("route", ""), decision.get("category", ""), decision.get("reason", ""), action,
                     application_id, utc_now()))

    def save_job(self, workspace: str, job: dict) -> int:
        """A job saved from the dashboard: tracked as Saved until its confirmation email moves it to Applied."""
        found = self.find_application(workspace, job["company"], job["title"])
        if found:
            return int(found["id"])
        return self.add_application(workspace, job["company"], job["title"], "Saved", utc_now(),
                                    location=job.get("location", ""), platform=job.get("source", ""),
                                    job_url=job.get("url", ""), created_by="dashboard",
                                    summary="Saved from the Jobs of the Week dashboard")

    # ------------------------------------------------------------ writing: the network

    def import_contacts(self, workspace: str, people: list[dict], source: str) -> tuple[int, int]:
        """Add connections (from LinkedIn's export, or the demo's sample). Someone already here (the same profile
        link, or the same name at the same company) is updated instead, keeping their stage, history and notes.
        Returns (added, updated)."""
        existing = self.contacts(workspace)
        by_link = {link: i for link, i in zip(existing["profile_url"], existing["id"]) if link}
        by_name = {(person_key(n), company_key(c)): i for n, c, i in zip(existing["name"], existing["company"],
                                                                         existing["id"])}
        added, updated, now = [], [], utc_now()
        for person in people:
            link, name = person.get("profile_url", ""), (person.get("name") or "").strip()
            key = (person_key(name), company_key(person.get("company", "")))
            if not name:
                continue
            known = by_link.get(link) if link else None
            known = known if known is not None else by_name.get(key)
            if known == -1:
                continue  # listed twice in the same file
            if known is not None:
                updated.append((person.get("company", ""), person.get("title", ""), person.get("connected_on", ""),
                                link, int(known), workspace))
            else:
                added.append((workspace, name, person.get("company", ""), person.get("title", ""),
                              person.get("relationship", ""), link, person.get("connected_on", ""), source, now))
                by_name[key] = -1
                if link:
                    by_link[link] = -1
        with self._lock, closing(self._connect()) as db, db:
            db.executemany("INSERT INTO contacts (workspace, name, company, title, relationship, profile_url, "
                           "connected_on, source, created_at) VALUES (?,?,?,?,?,?,?,?,?)", added)
            db.executemany("UPDATE contacts SET company = COALESCE(NULLIF(?, ''), company), "
                           "title = COALESCE(NULLIF(?, ''), title), connected_on = COALESCE(NULLIF(?, ''), "
                           "connected_on), profile_url = COALESCE(NULLIF(?, ''), profile_url) "
                           "WHERE id = ? AND workspace = ?", updated)
        return len(added), len(updated)

    def add_contact(self, workspace: str, name: str, company: str = "", *, source: str = "manual",
                    **fields) -> int:
        """One person, added by hand or met in an email. fields: any of CONTACT_FIELDS."""
        values = {"name": name.strip(), "company": company.strip(), **{k: (v or "").strip() if isinstance(v, str)
                                                                         else v for k, v in fields.items()}}
        columns = [c for c in CONTACT_FIELDS if c in values]
        return self._write(f"INSERT INTO contacts (workspace, {', '.join(columns)}, source, created_at) "
                           f"VALUES (?, {', '.join('?' * len(columns))}, ?, ?)",
                           (workspace, *[values[c] for c in columns], source, utc_now()))

    def update_contact(self, workspace: str, contact_id: int, **fields) -> None:
        """Change some of a contact's CONTACT_FIELDS."""
        fields = {k: v for k, v in fields.items() if k in CONTACT_FIELDS}
        if fields:
            self._write(f"UPDATE contacts SET {', '.join(f'{k} = ?' for k in fields)} WHERE id = ? AND workspace = ?",
                        (*fields.values(), contact_id, workspace))

    def add_touchpoint(self, workspace: str, contact_id: int, when: str, kind: str, summary: str, *,
                       email_id: str = "", application_id: int | None = None, next_step: str = "") -> str:
        """Log something that happened with a contact (TOUCH_KINDS). It moves them up the coffee-chat pipeline,
        never back. Returns their stage."""
        with self._lock, closing(self._connect()) as db, db:
            row = db.execute("SELECT stage, last_touch FROM contacts WHERE id = ? AND workspace = ?",
                             (contact_id, workspace)).fetchone()
            if row is None:
                return ""
            current, target = row["stage"] or "", TOUCH_KINDS.get(kind)
            stage = target if target and NETWORK_ORDER[target] > NETWORK_ORDER.get(current, -1) else current
            latest = row["last_touch"] or ""
            db.execute("INSERT INTO touchpoints (workspace, contact_id, happened_on, kind, summary, email_id, "
                       "application_id) VALUES (?,?,?,?,?,?,?)",
                       (workspace, contact_id, when, kind, summary, email_id, application_id))
            if kind == "moved":  # moved by hand, so it's not news from them: the last-contact date stays
                db.execute("UPDATE contacts SET stage = ? WHERE id = ?", (stage, contact_id))
            elif when >= latest:
                db.execute("UPDATE contacts SET stage = ?, last_touch = ?, next_step = ? WHERE id = ?",
                           (stage, when, next_step, contact_id))
            else:  # something from before the latest news: it can still move them up
                db.execute("UPDATE contacts SET stage = ? WHERE id = ?", (stage, contact_id))
        return stage

    def set_contact_stage(self, workspace: str, contact_id: int, stage: str, when: str) -> None:
        """Move a contact by hand, to any stage or off the board (stage '')."""
        self.update_contact(workspace, contact_id, stage=stage, next_step="")
        self.add_touchpoint(workspace, contact_id, when, "moved",
                            f"Moved to {stage} by hand" if stage else "Taken off the coffee-chat board")

    def delete_contacts(self, workspace: str, source: str | None = None) -> int:
        """Remove a workspace's contacts (only those from one source, if given) and their history."""
        where, params = "workspace = ?", [workspace]
        if source:
            where, params = where + " AND source = ?", params + [source]
        with self._lock, closing(self._connect()) as db, db:
            db.execute(f"DELETE FROM touchpoints WHERE workspace = ? AND contact_id IN "
                       f"(SELECT id FROM contacts WHERE {where})", [workspace, *params])
            return db.execute(f"DELETE FROM contacts WHERE {where}", params).rowcount

    def delete_workspace(self, workspace: str) -> None:
        for table in ("applications", "events", "emails", "contacts", "touchpoints", "preps"):
            self._write(f"DELETE FROM {table} WHERE workspace = ?", (workspace,))

    def purge_demo_workspaces(self, older_than_hours: int = 24) -> None:
        """Demo sessions leave a workspace behind; clear the ones nobody has touched for a day."""
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=older_than_hours)).isoformat()
        stale = self._read("SELECT workspace FROM (SELECT workspace, created_at FROM applications UNION ALL "
                           "SELECT workspace, created_at FROM contacts) WHERE workspace LIKE 'demo-%' "
                           "GROUP BY workspace HAVING MAX(created_at) < ?", (cutoff,))["workspace"]
        for workspace in stale:
            self.delete_workspace(workspace)

    # ------------------------------------------------------------ applying the AI's decision

    def apply_decision(self, workspace: str, email: dict, decision: dict) -> str:
        """Record one triaged email: create or move an application, or log a contact. Returns what happened, in
        words."""
        category, details = decision.get("category", ""), decision.get("details") or {}
        if category == "networking":
            action = self.apply_networking(workspace, email, details)
            self.log_email(workspace, email, decision, action, None)
            return action
        stage = CATEGORY_STAGE.get(category)
        company = (details.get("company") or "").strip()
        if not stage or not company:
            action = "Ignored" if not stage else "Skipped: no company found in the email"
            self.log_email(workspace, email, decision, action, None)
            return action

        role = (details.get("role") or "").strip()
        when = email["received"]
        summary = details.get("summary") or f"{stage}: {role or company}"
        found = self.find_application(workspace, company, role)
        moved = True  # whether this email set the application's stage
        if not found:
            app_id = self.add_application(workspace, company, role, stage, when, location=details.get("location", ""),
                                          platform=details.get("platform", ""), summary=summary,
                                          email_id=email["id"])
            action = f"Added {company}{f' – {role}' if role else ''} as {stage}"
        else:
            app_id = int(found["id"])
            self.add_event(workspace, app_id, when, stage, summary, email["id"])
            current = found["status"]
            # an email that arrives out of order ("received" after "interview") never moves an application back
            if current in ("Rejected", "Offer") and stage not in ("Rejected", "Offer"):
                action, moved = f"Logged on {found['company']} (stays {current})", False
            elif STAGE_ORDER[stage] >= STAGE_ORDER[current] or stage == "Rejected":
                previous = found.get("last_update")
                latest = max(pd.Timestamp(when), previous) if pd.notna(previous) else pd.Timestamp(when)
                self.set_status(workspace, app_id, stage, latest.isoformat(), details.get("next_step", ""),
                                details.get("next_step_date", ""))
                action = (f"Moved {found['company']} from {current} to {stage}" if stage != current
                          else f"Updated {found['company']} ({stage})")
            else:
                action, moved = f"Logged on {found['company']} (stays {current})", False
        prep = decision.get("prep") or {}
        if prep and not prep.get("failed") and stage == "Interview" and moved:  # the router wrote a prep pack
            self.save_prep(workspace, app_id, email["id"], when, prep)
            action += " · interview prep ready"
        action += self.log_recruiter(workspace, email, details, found["company"] if found else company, app_id,
                                     summary)
        self.log_email(workspace, email, decision, action, app_id)
        return action

    def apply_networking(self, workspace: str, email: dict, details: dict) -> str:
        """A person wrote to the student: a recruiter reaching out, a contact replying, a referral. They're added to
        the network (or found there) and move up the coffee-chat pipeline. Returns what happened, in words."""
        name = (details.get("name") or "").strip()
        if not name:
            return "Skipped: no person's name in the email"
        company, regarding = (details.get("company") or "").strip(), (details.get("regarding_company") or "").strip()
        if same_company(company_key(company), company_key(regarding)):
            regarding = ""
        address = parseaddr(email["sender"])[1].lower()
        found = self.find_contact(workspace, name, company or regarding, address)
        if found:
            contact_id, before = int(found["id"]), found["stage"]
            self.fill_in(workspace, found, company=company, title=details.get("title", ""), regarding=regarding,
                         relationship=details.get("relationship", ""), email=address)
            name = found["name"]  # as the student knows them: 'Casey Kim', not just 'Casey'
        else:
            contact_id, before = self.add_contact(workspace, name, company, source="email",
                                                  title=details.get("title", ""), regarding=regarding,
                                                  relationship=details.get("relationship", ""), email=address), ""
        referral = details.get("kind") == "referral"
        application = self.find_application(workspace, regarding or company, details.get("regarding_role", ""))
        application_id = int(application["id"]) if application else None
        stage = self.add_touchpoint(workspace, contact_id, email["received"], "referral" if referral
                                    else "email_received", details.get("summary") or email["subject"],
                                    email_id=email["id"], application_id=application_id,
                                    next_step=details.get("next_step", ""))
        if referral and application:  # the application's timeline shows it too
            self.add_event(workspace, application_id, email["received"], application["status"],
                           f"Referred by {name}", email["id"])
        who = f"{name} ({company or regarding})" if company or regarding else name
        if not found:
            return f"Added {who} to your network ({stage})"
        if stage != before:
            return f"Moved {who} from {before or 'your connections'} to {stage}"
        return f"Logged on {who} ({stage})"

    def log_recruiter(self, workspace: str, email: dict, details: dict, company: str, application_id: int,
                      summary: str) -> str:
        """An application email signed by a person (a recruiter, usually): they join the network, linked to the
        application. Returns words to add to the email's action."""
        name = (details.get("contact_name") or "").strip()
        if not name or not company:
            return ""
        address = parseaddr(email["sender"])[1].lower()
        found = self.find_contact(workspace, name, company, address)
        if found:
            contact_id = int(found["id"])
            self.fill_in(workspace, found, title=details.get("contact_title", ""), email=address)
        else:
            contact_id = self.add_contact(workspace, name, company, source="email", relationship="Recruiter",
                                          title=details.get("contact_title") or "Recruiting", email=address)
        self.add_touchpoint(workspace, contact_id, email["received"], "email_received", summary,
                            email_id=email["id"], application_id=application_id)
        return "" if found else f" · {name} added to your network"

    def fill_in(self, workspace: str, contact: dict, **fields) -> None:
        """Fill a contact's empty fields from an email (never overwriting what's there)."""
        blanks = {k: v.strip() for k, v in fields.items() if isinstance(v, str) and v.strip() and not contact.get(k)}
        self.update_contact(workspace, int(contact["id"]), **blanks)
