"""Shared, cached state for all pages: the job feed, news, the tracker database, the AI graphs, and the
current session's inbox workspace. Caches here are shared by every visitor; workspaces are per session.

The news takes seconds to fetch and an AI brief up to 20 seconds to write, so only the first visitor after the server
starts ever waits for them (and the server's warm-up fetches and writes them early, see prefetch). After that, when
they go out of date, visitors are shown the last ones while new ones are made in the background."""
import copy
import functools
import json
import logging
import threading
import time
import uuid

import pandas as pd
import streamlit as st

import interview_prep
import news
from config import fast_model_name, today_local
from email_agent import build_triage_graph, triage
from feed import JobFeed, this_week
from inbox import demo_inbox
from insights import jobs_brief, visa_brief
from network import Network, seed_sample_network
from tracker import Tracker


def in_background(task, name: str) -> None:
    threading.Thread(target=task, name=name, daemon=True).start()


def ttl_cache(seconds: int):
    """Like st.cache_data, but callable from any thread, such as the Copilot's tools and the warm-up (which have no
    Streamlit context). Only the first call waits for fetch(). After that, a value older than `seconds` is still
    returned at once while a background thread fetches a new one. One fetch runs at a time, and a fetch that finds
    nothing (an outage) keeps the last value."""
    def decorate(fetch):
        lock, fetching, state = threading.Lock(), threading.Lock(), {}

        def keep(value):
            if value:  # don't cache an outage
                with lock:
                    state.update(value=value, at=time.monotonic())

        def refresh():
            try:
                keep(fetch())
            finally:
                fetching.release()

        @functools.wraps(fetch)
        def cached():
            with lock:
                value, at = state.get("value"), state.get("at", 0.0)
            if value is not None:
                if time.monotonic() - at > seconds and fetching.acquire(blocking=False):
                    in_background(refresh, f"refresh-{fetch.__name__}")
                return value
            with fetching:  # the first fetch: a call made meanwhile waits for it, instead of fetching too
                with lock:
                    if "value" in state:
                        return state["value"]
                value = fetch()
                keep(value)
                return value
        return cached
    return decorate


def keep_latest(make):
    """For the AI briefs, LLM calls that take up to 20 seconds, on inputs (a key) that change every hour or two as the
    news and the jobs do. Only the first call waits for make(key). After that, a call with a new key gets the last
    brief at once while a background thread writes the new one, for the next visitor. Callable from any thread; one
    call to make() at a time. If it fails (an API error), the last brief stays and the next call tries again."""
    lock, making = threading.Lock(), threading.Lock()
    state = {"key": None, "value": None}

    def remember(key, value):
        with lock:
            state.update(key=key, value=value)

    def update(key):
        try:
            remember(key, make(key))
        except Exception:  # keep the last brief
            pass
        finally:
            making.release()

    @functools.wraps(make)
    def latest(key: str):
        with lock:
            value, current = state["value"], state["key"] == key
        if value is not None:
            if not current and making.acquire(blocking=False):
                in_background(lambda: update(key), f"update-{make.__name__}")
            return value
        with making:  # the first brief: a call made meanwhile waits for it, instead of asking the AI too
            with lock:
                if state["value"] is not None:
                    return state["value"]
            value = make(key)
            remember(key, value)
            return value
    return latest


@ttl_cache(3600)
def visa_news() -> list[dict]:
    return news.visa_news()


@ttl_cache(6 * 3600)
def federal_register() -> list[dict]:
    return news.federal_register()


@st.cache_resource(show_spinner=False)
def job_feed() -> JobFeed:
    return JobFeed()


@st.cache_resource(show_spinner=False)
def tracker() -> Tracker:
    store = Tracker()
    store.purge_demo_workspaces()
    return store


@st.cache_resource(show_spinner=False)
def triage_graph(model: str):
    """The email router. For an interview invitation it also writes a prep pack, from the company's news, its posting
    in the job feed and its H-1B record (see interview_prep.py)."""
    return build_triage_graph(research=functools.partial(interview_prep.research, jobs=job_feed().jobs))


@keep_latest
def _jobs_brief(stats_json: str) -> str:
    return jobs_brief(json.loads(stats_json))


def ai_jobs_brief(jobs: pd.DataFrame) -> str:
    """This week's AI market brief, from the week's numbers: written again when they change (a feed refresh, or
    postings leaving the week), and returned at once after the first (see keep_latest)."""
    from copilot import market_stats  # the Copilot's own numbers, so the brief and the Copilot agree
    stats = market_stats(this_week(jobs, 7), 7, total_feed=len(jobs))
    return _jobs_brief(json.dumps(stats, sort_keys=True, default=str))


@keep_latest
def _visa_brief(sources_json: str) -> tuple[str, list[dict]]:
    return visa_brief(*json.loads(sources_json))


def ai_visa_brief(rules: list[dict], headlines: list[dict]) -> tuple[str, list[dict]]:
    """The AI brief on what changed: written again when the rules or headlines change (one LLM call per news
    refresh), and returned at once after the first (see keep_latest)."""
    slim_rules = [{key: rule.get(key) for key in ("title", "type", "date", "url", "abstract", "comments_close")}
                  for rule in rules[:12]]
    slim_news = [{"title": item["title"], "link": item["link"], "source": item["source"],
                  "date": f"{item['published']:%b} {item['published'].day}" if item.get("published") else ""}
                 for item in headlines[:20]]
    return _visa_brief(json.dumps([slim_rules, slim_news]))


def prefetch() -> None:
    """Fetches the news, writes both AI briefs and reads the demo inbox (writing its interview prep packs), in
    background threads, so the first visitors to the Jobs, International and Tracker pages (and the Copilot) find them
    ready. Called once per server, by the warm-up in st_recruiting.py."""
    def quietly(task):
        def run():
            try:
                task()
            except Exception as err:  # e.g. no API key: the page tries again when it's opened, and says what
                logging.getLogger(__name__).warning(  # went wrong
                    "Prefetching %s failed: %s: %s", task.__name__, type(err).__name__, err)
        return run

    def visa():
        rules, headlines = news.in_parallel(lambda fetch: fetch(), [federal_register, visa_news])
        if rules or headlines:
            ai_visa_brief(rules, headlines)

    def jobs():
        ai_jobs_brief(job_feed().jobs())

    def inbox():
        read_emails([message for message in demo_inbox() if not message["live"]])

    for task in (visa, jobs, inbox):
        in_background(quietly(task), f"prefetch-{task.__name__}")


# ---------------------------------------------------------------- the session's inbox

def workspace() -> str:
    """Which applications this session sees: its demo inbox, or the real inbox it connected."""
    if "workspace" not in st.session_state:
        st.session_state.workspace = f"demo-{uuid.uuid4().hex[:12]}"
        st.session_state.inbox_mode = "demo"
        st.session_state.live_delivered = {}  # demo emails "arriving" now: id -> arrival time
    return st.session_state.workspace


def demo_messages() -> list[dict]:
    """The demo inbox as it stands: the past emails, plus the 'live' ones delivered so far (dated on arrival)."""
    delivered = st.session_state.get("live_delivered", {})
    messages = []
    for message in demo_inbox():
        if message["live"]:
            if message["id"] not in delivered:
                continue
            message = {**message, "received": delivered[message["id"]]}
        messages.append(message)
    return messages


_demo_reads: dict[tuple[str, str, str], dict] = {}  # (demo email id, day received, today) -> the router's decision
_demo_reads_lock = threading.Lock()


def read_emails(messages: list[dict]) -> list[dict]:
    """The AI router's decision on each email, in order. The demo inbox's emails are the same for every visitor, so the
    router reads each of them once per server and day (it's told the date), and later visitors get its decisions at
    once; one who arrives during a read waits for it instead of paying for another. Any other email (a connected
    inbox's, or one pasted in) is read for its visitor alone. A failed read isn't kept, so the next sync tries again;
    nor is a read whose interview prep pack failed (that email is filed without one), so the next visitor's tries
    again."""
    today, demo_ids = today_local().isoformat(), {message["id"] for message in demo_inbox()}
    keys = [(m["id"], m["received"][:10], today) if m["id"] in demo_ids else None for m in messages]
    if not any(keys):
        return triage(triage_graph(fast_model_name()), messages)
    with _demo_reads_lock:
        todo = [i for i, key in enumerate(keys) if key not in _demo_reads]
        fresh = dict(zip(todo, triage(triage_graph(fast_model_name()), [messages[i] for i in todo])))
        _demo_reads.update({keys[i]: decision for i, decision in fresh.items()
                            if keys[i] is not None and decision["route"] != "error"
                            and not decision.get("prep", {}).get("failed")})
        return [copy.deepcopy(_demo_reads[key]) if key in _demo_reads else fresh[i] for i, key in enumerate(keys)]


def sync(messages: list[dict]) -> list[tuple[dict, dict, str]]:
    """Triage the emails the tracker hasn't seen, then apply them oldest first. Returns (email, decision, action)."""
    store, ws = tracker(), workspace()
    st.session_state.last_sync = time.time()  # "last checked", shown under a connected inbox
    seen = store.seen_email_ids(ws)
    new = [m for m in messages if m["id"] not in seen]
    if not new:
        return []
    decisions = read_emails(new)
    results = []
    for message, decision in sorted(zip(new, decisions), key=lambda pair: pair[0]["received"]):
        if decision["route"] == "error":
            results.append((message, decision, f"Couldn't read this email ({decision['reason'][:120]})"))
            continue  # not logged, so the next sync tries again
        results.append((message, decision, store.apply_decision(ws, message, decision)))
    return results


def ensure_demo_network() -> None:
    """Jordan's sample LinkedIn connections, put into each demo workspace once (again after Reset demo)."""
    ws = workspace()
    if st.session_state.get("inbox_mode") != "demo" or st.session_state.get("demo_network") == ws:
        return
    st.session_state.demo_network = ws  # before seeding, so it never happens twice
    if tracker().contacts(ws).empty:
        seed_sample_network(tracker(), ws)


def network() -> Network:
    """The session's contacts, indexed by company: who the student knows at each employer."""
    return Network(tracker().contacts(workspace()))


def ensure_demo_synced(read=sync) -> bool:
    """Read the demo inbox into the tracker if no page has yet this session: the Tracker does on its first visit, the
    Copilot before its first answer, so its tracker agent sees Jordan's applications even when it's opened first.
    read(messages) does the reading; the Tracker's shows each email in a status box. True if it read it just now."""
    if st.session_state.get("inbox_mode") != "demo" or st.session_state.get("demo_synced"):
        return False
    st.session_state.demo_synced = True  # before reading, so no page ever reads it twice
    read(demo_messages())
    return True
