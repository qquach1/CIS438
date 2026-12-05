#!/usr/bin/env python3
# Run from this folder:  streamlit run st_recruiting.py
"""Simon Career Hub: an MBA recruiting platform with a live jobs dashboard, an international-student hub,
an inbox-synced application tracker, and a multi-agent Career Copilot."""
import streamlit as st

st.set_page_config(page_title="Simon Career Hub", page_icon="🎓", layout="wide")

from config import endpoint_host, fast_model_name, chat_model_name, load_settings  # noqa: E402
from ui import CSS, FOOTER  # noqa: E402

st.html(CSS)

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
    from app_data import job_feed, workspace
    from companies import EMPLOYERS

workspace()  # every session starts with its own demo inbox

nav.PAGES.update({
    "jobs": st.Page(page_jobs.render, title="Jobs of the Week", icon=":material/trending_up:", default=True),
    "international": st.Page(page_international.render, title="International Hub", icon=":material/public:",
                             url_path="international"),
    "tracker": st.Page(page_tracker.render, title="Application Tracker", icon=":material/inbox:", url_path="tracker"),
    "copilot": st.Page(page_copilot.render, title="Career Copilot", icon=":material/smart_toy:", url_path="copilot"),
})
page = st.navigation(list(nav.PAGES.values()), position="top")

with st.sidebar:
    st.markdown("## 🎓 Simon Career Hub")
    st.caption("MBA recruiting, sponsorship insights and an AI copilot, in one place.")
    st.divider()
    inbox = ("Demo inbox (Jordan, a sample student)" if st.session_state.get("inbox_mode") == "demo"
             else f"Connected: {st.session_state.get('imap', {}).get('address', 'your inbox')}")
    st.markdown(f"**Tracker inbox**  \n{inbox}")
    feed = job_feed()
    st.markdown(
        "**Data sources**\n"
        f"- 💼 {len(EMPLOYERS)} employers' job boards (Greenhouse, Lever, Ashby, Amazon), refreshed every 6 hours\n"
        "- 🏛️ USCIS H-1B Employer Data Hub, FY2019–FY2022\n"
        "- 📜 Federal Register rules and notices\n"
        "- 📰 Google News on OPT, CPT, H-1B and F-1 visas")
    st.markdown(f"**AI models** (via {endpoint_host()})\n"
                f"- {chat_model_name()}: Career Copilot, visa brief\n"
                f"- {fast_model_name()}: email router, jobs brief, sponsorship check")
    st.divider()
    st.caption("A CIS438 student project. Not affiliated with or endorsed by the University of Rochester or Simon "
               "Business School. The demo inbox is made up.")

page.run()
st.html(FOOTER)
