#!/usr/bin/env python3
# Run from this folder:  streamlit run st_recruiting.py
"""Simon Career Hub: an MBA recruiting platform with a live jobs dashboard, an international-student hub,
an inbox-synced application tracker, and a multi-agent Career Copilot."""
import importlib
import inspect
import threading
from pathlib import Path

import streamlit as st

st.set_page_config(page_title="Simon Career Hub", page_icon=str(Path(__file__).parent / "assets" / "seal-64.png"),
                   layout="wide")

import nav  # noqa: E402
import page_welcome  # noqa: E402
from config import endpoint_host, fast_model_name, chat_model_name, load_settings  # noqa: E402
from ui import CSS, FOOTER, SEAL, sidebar  # noqa: E402

st.html(CSS)
st.logo(str(SEAL), size="large")

if not load_settings():
    st.error("No OpenAI API key found. Locally, put `OPENAI_API_KEY=sk-...` in a `.env` file in this folder or any "
             "folder above it. On Streamlit Community Cloud, add `OPENAI_API_KEY` under the app's **Settings → Secrets**.")
    st.stop()

# A new server takes a while to start: the five app pages import LangChain, LangGraph and pandas, and the H-1B table
# behind the jobs' sponsorship checks takes seconds to build. So each page imports its module when it runs, and a
# background thread does all of it while the first visitor reads the title page, which shows at once.
APP_PAGES = ["page_jobs", "page_international", "page_tracker", "page_network", "page_copilot"]


def load_app_pages() -> None:
    for module in APP_PAGES:
        importlib.import_module(module)


@st.cache_resource(show_spinner=False)
def warm_up() -> threading.Event:
    """Starts loading the app pages, then the H-1B table, in a background thread (once per server). The returned
    event is set when it's done. A page opened sooner waits for the modules it imports (Python lets one thread import
    a module at a time). Then it fetches the news, writes the AI briefs and reads the demo inbox, which take seconds
    more (app_data.prefetch)."""
    ready = threading.Event()

    def load():
        try:
            load_app_pages()
            import h1b
            h1b.employer_sponsorship()
        except Exception:  # the page that needs it shows the error when it's opened
            pass
        finally:
            ready.set()
        try:
            import app_data
            app_data.prefetch()
        except Exception:
            pass

    threading.Thread(target=load, name="warm-up", daemon=True).start()
    return ready


def app_page(module: str):
    def run():
        importlib.import_module(module).render()
    return run


# The title page is the default, kept out of the menu (the seal goes back to it). Older Streamlit versions can't hide
# a page, so there it's listed at the top of the menu instead.
hidden = {"visibility": "hidden"} if "visibility" in inspect.signature(st.Page).parameters else {}
pages = {  # this run's own; nav.PAGES is shared by every session, so it may hold another session's by now
    "welcome": st.Page(page_welcome.render, title="Simon Career Hub", icon=":material/home:", default=True, **hidden),
    "jobs": st.Page(app_page("page_jobs"), title="Jobs of the Week", icon=":material/trending_up:", url_path="jobs"),
    "international": st.Page(app_page("page_international"), title="International Hub", icon=":material/public:",
                             url_path="international"),
    "tracker": st.Page(app_page("page_tracker"), title="Application Tracker", icon=":material/inbox:",
                       url_path="tracker"),
    "network": st.Page(app_page("page_network"), title="Networking", icon=":material/handshake:",
                       url_path="networking"),
    "copilot": st.Page(app_page("page_copilot"), title="Career Copilot", icon=":material/smart_toy:",
                       url_path="copilot"),
}
nav.PAGES.update(pages)
page = st.navigation({"": [pages["welcome"]],
                      "Discover": [pages["jobs"], pages["international"]],
                      "Your search": [pages["tracker"], pages["network"], pages["copilot"]]}, position="sidebar")

if page is pages["welcome"]:
    page.run()
    warm_up()  # after the page, so the page shows first
    st.stop()

ready = warm_up()
with st.spinner(f"Opening {page.title}…"):
    load_app_pages()
    if page is pages["jobs"] or page is pages["international"]:  # both open on the H-1B table
        ready.wait(timeout=90)
from app_data import ensure_demo_network, workspace  # noqa: E402
from companies import EMPLOYERS  # noqa: E402

workspace()  # every session starts with its own demo inbox
ensure_demo_network()  # and Jordan's sample LinkedIn connections

connected = st.session_state.get("inbox_mode") == "imap"
inbox, inbox_detail = (("Connected", st.session_state.get("imap", {}).get("address", "your inbox")) if connected
                       else ("Demo inbox", "Jordan, a sample student"))
with st.sidebar:
    st.html(sidebar(inbox, inbox_detail, connected, len(EMPLOYERS), chat_model_name(), fast_model_name(),
                    endpoint_host()))

page.run()
st.html(FOOTER)
