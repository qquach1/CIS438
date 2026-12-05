"""The live jobs feed, shared by every page and the Career Copilot.

Fetching ~80 job boards takes up to a minute, so the app never waits for it: it starts from the last
saved snapshot (data/jobs_snapshot.json.gz), refreshes in a background thread every few hours, and
saves each fresh fetch as the new snapshot.
"""
import threading
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import pandas as pd

import h1b
import sponsorship
from jobs import SNAPSHOT_FILE, fetch_all, load_snapshot, save_snapshot

REFRESH_HOURS = 6


class JobFeed:
    def __init__(self):
        self.frame = load_snapshot()
        self.fetched_at = (datetime.fromtimestamp(SNAPSHOT_FILE.stat().st_mtime, tz=timezone.utc)
                           if SNAPSHOT_FILE.exists() else None)
        self.status: dict[str, str] = {}
        self.refreshing = False
        self.error = ""
        self._lock = threading.Lock()

    @property
    def stale(self) -> bool:
        return self.fetched_at is None or datetime.now(timezone.utc) - self.fetched_at > timedelta(hours=REFRESH_HOURS)

    def refresh_in_background(self) -> bool:
        """Start a refresh unless one is running. Returns True if one is running now."""
        with self._lock:
            if not self.refreshing:
                self.refreshing = True
                threading.Thread(target=self._refresh, daemon=True, name="job-feed-refresh").start()
        return True

    def _refresh(self) -> None:
        try:
            frame, status = fetch_all()
            self.status = status
            if len(frame) >= 50:  # a network outage shouldn't replace a good snapshot with an empty feed
                self.frame, self.fetched_at, self.error = frame, datetime.now(timezone.utc), ""
                try:
                    save_snapshot(frame)
                except OSError:
                    pass
            else:
                self.error = "Most job boards didn't respond; showing the last snapshot."
        except Exception as err:  # keep serving the snapshot
            self.error = f"Refresh failed ({type(err).__name__}); showing the last snapshot."
        finally:
            self.refreshing = False

    def jobs(self) -> pd.DataFrame:
        """The feed with each employer's H-1B record and each posting's sponsorship status attached."""
        return with_sponsorship(self.frame)


@lru_cache(maxsize=512)
def _sponsorship_for(company: str) -> tuple[int, int]:
    profile = h1b.sponsor_profile(company)
    if not profile["found"]:
        return 0, 0
    return profile["total_approvals_latest"], profile["initial_approvals_latest"]


def with_sponsorship(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    known = h1b.employer_sponsorship().set_index("company")
    approvals, initial = [], []
    for company in frame["company"]:
        if company in known.index:
            approvals.append(int(known.at[company, "h1b_approvals"]))
            initial.append(int(known.at[company, "h1b_initial"]))
        else:  # e.g. an employer found through JSearch
            total, new = _sponsorship_for(company)
            approvals.append(total)
            initial.append(new)
    frame["h1b_approvals"], frame["h1b_initial"] = approvals, initial
    frame["sponsor"] = frame["h1b_approvals"].map(h1b.sponsor_tier)
    # The posting's own words first; the employer's record only for postings that don't say
    verdicts = frame["visa_posting"] if "visa_posting" in frame else [sponsorship.NOT_STATED] * len(frame)
    frame["visa"] = [sponsorship.status(verdict, n) for verdict, n in zip(verdicts, approvals)]
    # ...and for those, whether the same employer's other postings rule sponsorship out
    ruled_out = frame["visa"].isin(sponsorship.RULED_OUT).groupby(frame["company"]).transform("sum")
    postings = frame.groupby("company")["company"].transform("size")
    frame["visa_employer"] = [sponsorship.employer_note(company, int(n), int(total))
                              if state in sponsorship.FROM_RECORD else ""
                              for company, n, total, state in zip(frame["company"], ruled_out, postings, frame["visa"])]
    return frame


def this_week(frame: pd.DataFrame, days: int = 7) -> pd.DataFrame:
    cutoff = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=days)
    return frame[frame["posted"] >= cutoff]
