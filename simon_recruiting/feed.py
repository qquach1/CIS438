"""The live jobs feed, shared by every page and the Career Copilot.

Fetching ~80 job boards takes up to a minute, so the app never waits for it: it starts from the last
saved snapshot (data/jobs_snapshot.json.gz), refreshes every few hours, and saves each fresh fetch as the
new snapshot.

The refresh runs in a Python process of its own: this file, run as a script. Reading thousands of postings keeps
a CPU busy, and a Python process runs one thread's code at a time, so inside the server it would hold up every
visitor's pages. (It isn't started with multiprocessing: Streamlit makes the app's script the __main__ module,
and a multiprocessing child would run that script again.)
"""
import os
import pickle
import subprocess
import sys
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import pandas as pd

import h1b
import jobs
import sponsorship
from jobs import SNAPSHOT_FILE, fetch_all, load_snapshot, save_snapshot

REFRESH_HOURS = 6
MIN_JOBS = 50  # fewer means most job boards didn't respond: keep the last snapshot
REFRESH_TIMEOUT = 60 * 60  # seconds. A refresh takes minutes (more on a small cloud machine); this stops a stuck one
# On Windows the refresh gets no console window and a lower priority than the server, so pages come first.
# Elsewhere it lowers its own priority.
WINDOWS_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)


class JobFeed:
    def __init__(self):
        self.frame = load_snapshot()
        self.fetched_at = (datetime.fromtimestamp(SNAPSHOT_FILE.stat().st_mtime, tz=timezone.utc)
                           if SNAPSHOT_FILE.exists() else None)
        self.status: dict[str, str] = {}
        self.refreshing = False
        self.error = ""
        self._lock = threading.Lock()
        # Greenhouse descriptions and the AI's sponsorship verdicts, kept from one refresh to the next so each
        # refresh only fetches and reads what's new
        self._caches = {"details": {}, "verdicts": {}}
        self._jobs: tuple[pd.DataFrame, pd.DataFrame] | None = None  # (frame, its jobs()), worked out once per frame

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
        """Waits for the refresh's own process, which fetches the jobs and saves the snapshot."""
        try:
            frame, status, self._caches = refresh_in_child_process(self._caches)
            self.status = status
            if len(frame) >= MIN_JOBS:
                self.frame, self.fetched_at, self.error = frame, datetime.now(timezone.utc), ""
            else:
                self.error = "Most job boards didn't respond; showing the last snapshot."
        except Exception as err:  # keep serving the snapshot
            self.error = f"Refresh failed ({type(err).__name__}); showing the last snapshot."
        finally:
            self.refreshing = False

    def jobs(self) -> pd.DataFrame:
        """The feed with each employer's H-1B record and each posting's sponsorship status attached. Every page and
        the Copilot ask for it, so it's worked out once per refresh; each caller gets its own (shallow) copy."""
        frame, done = self.frame, self._jobs
        if done is None or done[0] is not frame:
            done = self._jobs = (frame, with_sponsorship(frame))
        return done[1].copy(deep=False)


def refresh_in_child_process(caches: dict) -> tuple[pd.DataFrame, dict, dict]:
    """Runs refresh() in a new Python process and returns its result. The two processes exchange files in a
    temporary folder. If the refresh fails, its error message goes to the server's log."""
    with tempfile.TemporaryDirectory(prefix="job-feed-", ignore_cleanup_errors=True) as folder:
        task, result = Path(folder, "task.pickle"), Path(folder, "result.pickle")
        task.write_bytes(pickle.dumps(caches))
        child = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(task), str(result)],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                               text=True, errors="replace", timeout=REFRESH_TIMEOUT, creationflags=WINDOWS_FLAGS)
        if child.returncode:
            sys.stderr.write(child.stderr)
            child.check_returncode()
        return pickle.loads(result.read_bytes())


def refresh(caches: dict) -> tuple[pd.DataFrame, dict, dict]:
    """The refresh itself, in its own process: fetch every board and save a good result as the new snapshot.
    Returns the jobs, each source's status and the updated caches."""
    jobs.DETAILS.update(caches["details"])
    sponsorship.AI_VERDICTS.update(caches["verdicts"])
    frame, status = fetch_all()
    if len(frame) >= MIN_JOBS:  # a network outage shouldn't replace a good snapshot with an empty feed
        try:
            save_snapshot(frame)
        except OSError:  # e.g. a read-only disk: the app still shows the fresh jobs until it restarts
            pass
    return frame, status, {"details": jobs.DETAILS, "verdicts": sponsorship.AI_VERDICTS}


@lru_cache(maxsize=512)
def _sponsorship_for(company: str) -> tuple[int, int]:
    profile = h1b.sponsor_profile(company)
    if not profile["found"]:
        return 0, 0
    return profile["total_approvals_latest"], profile["initial_approvals_latest"]


def with_sponsorship(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    known = h1b.employer_sponsorship().set_index("company")
    approvals = frame["company"].map(known["h1b_approvals"])
    initial = frame["company"].map(known["h1b_initial"])
    others = {company: _sponsorship_for(company)  # e.g. employers found through JSearch
              for company in frame.loc[approvals.isna(), "company"].unique()}
    frame["h1b_approvals"] = approvals.fillna(frame["company"].map({c: n for c, (n, _) in others.items()})).astype(int)
    frame["h1b_initial"] = initial.fillna(frame["company"].map({c: n for c, (_, n) in others.items()})).astype(int)
    frame["sponsor"] = frame["h1b_approvals"].map(h1b.sponsor_tier)
    # The posting's own words first; the employer's record only for postings that don't say
    verdicts = frame["visa_posting"] if "visa_posting" in frame else [sponsorship.NOT_STATED] * len(frame)
    frame["visa"] = [sponsorship.status(verdict, int(n)) for verdict, n in zip(verdicts, frame["h1b_approvals"])]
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


if __name__ == "__main__":  # the refresh's own process: python feed.py TASK RESULT (see refresh_in_child_process)
    if hasattr(os, "nice"):
        os.nice(10)  # a lower priority than the server's, so pages come first
    task, result = map(Path, sys.argv[1:3])
    result.write_bytes(pickle.dumps(refresh(pickle.loads(task.read_bytes()))))
