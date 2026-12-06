#!/usr/bin/env python3
# Run from this folder:  streamlit run st_recruiting.py
"""Simon Career Hub: an MBA recruiting platform with a live jobs dashboard, an international-student hub,
an inbox-synced application tracker, and a multi-agent Career Copilot."""
from pathlib import Path

import streamlit as st

st.set_page_config(page_title="Simon Career Hub", page_icon=str(Path(__file__).parent / "assets" / "seal-64.png"),
                   layout="wide")

from config import endpoint_host, fast_model_name, chat_model_name, load_settings  # noqa: E402
from ui import CSS, FOOTER, SEAL, sidebar  # noqa: E402

st.html(CSS)
st.logo(str(SEAL), size="large")

if not load_settings():
    st.error("No OpenAI API key found. Locally, put `OPENAI_API_KEY=sk-...` in a `.env` file in this folder or any "
             "folder above it. On Streamlit Community Cloud, add `OPENAI_API_KEY` under the app's **Settings → Secrets**.")
    st.stop()

with st.spinner("Starting Simon Career Hub…"):  # LangChain and LangGraph take a few seconds to import
    import nav
    import page_copilot
    import page_international
    import page_jobs
    import page_tracker
    from app_data import workspace
    from companies import EMPLOYERS

workspace()  # every session starts with its own demo inbox

nav.PAGES.update({
    "jobs": st.Page(page_jobs.render, title="Jobs of the Week", icon=":material/trending_up:", default=True),
    "international": st.Page(page_international.render, title="International Hub", icon=":material/public:",
                             url_path="international"),
    "tracker": st.Page(page_tracker.render, title="Application Tracker", icon=":material/inbox:", url_path="tracker"),
    "copilot": st.Page(page_copilot.render, title="Career Copilot", icon=":material/smart_toy:", url_path="copilot"),
})
page = st.navigation({"Discover": [nav.PAGES["jobs"], nav.PAGES["international"]],
                      "Your search": [nav.PAGES["tracker"], nav.PAGES["copilot"]]}, position="sidebar")

connected = st.session_state.get("inbox_mode") == "imap"
inbox, inbox_detail = (("Connected", st.session_state.get("imap", {}).get("address", "your inbox")) if connected
                       else ("Demo inbox", "Jordan, a sample student"))
with st.sidebar:
    st.html(sidebar(inbox, inbox_detail, connected, len(EMPLOYERS), chat_model_name(), fast_model_name(),
                    endpoint_host()))

page.run()
st.html(FOOTER)
