"""Shared, cached state for all pages: the job feed, news, the tracker database, the AI graphs, and the
current session's inbox workspace. Caches here are shared by every visitor; workspaces are per session."""
import functools
import json
import threading
import time
import uuid

import streamlit as st

import news
from config import fast_model_name
from email_agent import build_triage_graph, triage
from feed import JobFeed
from inbox import demo_inbox
from insights import jobs_brief, visa_brief
from network import Network, seed_sample_network
from tracker import Tracker


def ttl_cache(seconds: int):
    """Like st.cache_data, but callable from the Copilot's tool threads too (which have no Streamlit context)."""
    def decorate(fetch):
        lock, state = threading.Lock(), {}

        @functools.wraps(fetch)
        def cached():
            with lock:
                if "value" in state and time.time() - state["at"] < seconds:
                    return state["value"]
            value = fetch()
            if value:  # don't cache an outage
                with lock:
                    state.update(value=value, at=time.time())
            return value or state.get("value", value)
        return cached
    return decorate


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
    return build_triage_graph()


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def cached_jobs_brief(stats_json: str) -> str:
    return jobs_brief(json.loads(stats_json))


@st.cache_data(ttl=6 * 3600, show_spinner=False)
def _cached_visa_brief(rules_json: str, headlines_json: str) -> tuple[str, list[dict]]:
    return visa_brief(json.loads(rules_json), json.loads(headlines_json))


def ai_visa_brief(rules: list[dict], headlines: list[dict]) -> tuple[str, list[dict]]:
    """The AI brief on what changed, cached per set of sources (one LLM call per news refresh)."""
    slim_rules = [{key: rule.get(key) for key in ("title", "type", "date", "url", "abstract", "comments_close")}
                  for rule in rules[:12]]
    slim_news = [{"title": item["title"], "link": item["link"], "source": item["source"],
                  "date": f"{item['published']:%b} {item['published'].day}" if item.get("published") else ""}
                 for item in headlines[:20]]
    return _cached_visa_brief(json.dumps(slim_rules), json.dumps(slim_news))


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


def sync(messages: list[dict]) -> list[tuple[dict, dict, str]]:
    """Triage the emails the tracker hasn't seen, then apply them oldest first. Returns (email, decision, action)."""
    store, ws = tracker(), workspace()
    st.session_state.last_sync = time.time()  # "last checked", shown under a connected inbox
    seen = store.seen_email_ids(ws)
    new = [m for m in messages if m["id"] not in seen]
    if not new:
        return []
    decisions = triage(triage_graph(fast_model_name()), new)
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
