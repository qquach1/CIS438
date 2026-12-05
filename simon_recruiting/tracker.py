"""The application tracker's database (SQLite): applications, their timeline, and every email triaged.

Everything belongs to a workspace: one per connected inbox, and a throwaway one per demo session.
The AI never writes here directly: email_agent.py decides what an email means, and apply_decision()
turns that decision into a status change with plain, predictable code.
"""
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pandas as pd

from build_h1b_data import employer_key
from config import RUNTIME_DIR, TRACKER_DB

STAGES = ["Saved", "Applied", "Assessment", "Interview", "Offer", "Rejected"]
STAGE_ORDER = {stage: i for i, stage in enumerate(STAGES)}
ACTIVE = ("Applied", "Assessment", "Interview")
CATEGORY_STAGE = {"application_received": "Applied", "assessment": "Assessment", "interview": "Interview",
                  "offer": "Offer", "rejection": "Rejected"}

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
CREATE INDEX IF NOT EXISTS applications_workspace ON applications (workspace);
CREATE INDEX IF NOT EXISTS events_workspace ON events (workspace, application_id);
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

    def seen_email_ids(self, workspace: str) -> set[str]:
        return set(self._read("SELECT email_id FROM emails WHERE workspace = ?", (workspace,))["email_id"])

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

    def delete_workspace(self, workspace: str) -> None:
        for table in ("applications", "events", "emails"):
            self._write(f"DELETE FROM {table} WHERE workspace = ?", (workspace,))

    def purge_demo_workspaces(self, older_than_hours: int = 24) -> None:
        """Demo sessions leave a workspace behind; clear the ones nobody has touched for a day."""
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=older_than_hours)).isoformat()
        stale = self._read("SELECT workspace FROM applications WHERE workspace LIKE 'demo-%' "
                           "GROUP BY workspace HAVING MAX(created_at) < ?", (cutoff,))["workspace"]
        for workspace in stale:
            self.delete_workspace(workspace)

    # ------------------------------------------------------------ applying the AI's decision

    def apply_decision(self, workspace: str, email: dict, decision: dict) -> str:
        """Record one triaged email: create or move an application. Returns what happened, in words."""
        category, details = decision.get("category", ""), decision.get("details") or {}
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
                action = f"Logged on {found['company']} (stays {current})"
            elif STAGE_ORDER[stage] >= STAGE_ORDER[current] or stage == "Rejected":
                previous = found.get("last_update")
                latest = max(pd.Timestamp(when), previous) if pd.notna(previous) else pd.Timestamp(when)
                self.set_status(workspace, app_id, stage, latest.isoformat(), details.get("next_step", ""),
                                details.get("next_step_date", ""))
                action = (f"Moved {found['company']} from {current} to {stage}" if stage != current
                          else f"Updated {found['company']} ({stage})")
            else:
                action = f"Logged on {found['company']} (stays {current})"
        self.log_email(workspace, email, decision, action, app_id)
        return action
