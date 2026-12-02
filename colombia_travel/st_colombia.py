#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Run from this folder:  streamlit run st_colombia.py
"""Colombia Travel Assistant: a chat front end for the multi-agent travel assistant in assistant.py."""
import json
import uuid
from datetime import date

import streamlit as st

st.set_page_config(page_title="Colombia Travel Assistant", page_icon="🇨🇴")

from config import CHROMA_DIR, DB_PATH, chat_model_name, load_settings  # noqa: E402

AGENT_NAMES = {
    "travel_assistant": "Supervisor",
    "router_agent": "Router",
    "travel_info_agent": "Travel info agent",
    "accommodation_booking_agent": "Accommodation agent",
}
TOOL_PROGRESS = {
    "search_travel_info": "Searching the Wikivoyage guides…",
    "weather_forecast": "Checking the live weather…",
}
EXAMPLES = [
    "What are the must-see sights in Cartagena's old city?",
    "What's the weather like in Medellín this weekend?",
    "Which hotels in Cartagena have a room this weekend for under $150 a night?",
    "I'll be in Salento from December 18 to 20. What should I do there, and where can I stay?",
]
FLAG_STRIPE = ('<div style="height:6px;border-radius:3px;margin:-0.5rem 0 1rem;'
               'background:linear-gradient(90deg,#FCD116 0 50%,#003893 50% 75%,#CE1126 75%)"></div>')

st.title("Colombia Travel Assistant")
st.markdown(FLAG_STRIPE, unsafe_allow_html=True)

if not load_settings():
    st.error("No OpenAI API key found. Locally, put `OPENAI_API_KEY=sk-...` in a `.env` file in this folder or any "
             "folder above it. On Streamlit Community Cloud, add `OPENAI_API_KEY` under the app's **Settings → Secrets**.")
    st.stop()

with st.spinner("Starting the travel assistant…"):  # LangChain and Chroma take a few seconds to import
    from assistant import MODES, TravelAssistant, shorten
    from build_hotels_db import build_hotels_db
    from build_knowledge_base import build_knowledge_base


def build_missing_data():
    """A fresh deploy without the prebuilt data builds it once (the knowledge base takes a few minutes)."""
    if not DB_PATH.exists():
        build_hotels_db()
    if not (CHROMA_DIR / "chroma.sqlite3").exists():
        with st.status("Building the travel knowledge base from Wikivoyage (first run only)…", expanded=True) as box:
            build_knowledge_base(progress=st.write)
            box.update(label="Knowledge base ready", state="complete", expanded=False)


@st.cache_resource(show_spinner="Starting the travel assistant…")
def load_assistant(model: str) -> TravelAssistant:
    return TravelAssistant(model)


def new_conversation():
    st.session_state.thread_id = str(uuid.uuid4())
    st.session_state.history = []


def queue_question(question: str):
    st.session_state.queued_question = question


def progress_label(step) -> str:
    if step.kind in ("route", "handoff"):
        return f"Asking the {AGENT_NAMES[step.name].lower()}…"
    if step.kind == "tool_call":
        return TOOL_PROGRESS.get(step.name, "Querying the hotel database…")
    if step.kind == "reply":
        return "Putting the answer together…"
    return "Reading the results…"


def done_label(agents: list[str]) -> str:
    if not agents:
        return "Answered directly"
    return "Answered with the " + " and the ".join(AGENT_NAMES[a].lower() for a in agents)


def render_step(step, answer: str = ""):
    who = AGENT_NAMES.get(step.actor, step.actor)
    if step.kind in ("route", "handoff"):
        st.markdown(f"🧭 **{who}** → {AGENT_NAMES[step.name]}")
    elif step.kind == "tool_call":
        st.markdown(f"🔧 **{who}** calls `{step.name}`")
        args = json.loads(step.detail)
        if step.name.startswith("sql_db_query") and "query" in args:
            st.code(args["query"], language="sql", wrap_lines=True)
        elif args:
            st.code(", ".join(f"{key}={value!r}" for key, value in args.items()), language=None, wrap_lines=True)
    elif step.kind == "tool_result":
        st.code(shorten(step.detail, 600), language=None, wrap_lines=True)
    elif step.kind == "reply" and step.detail.strip() != answer.strip():  # the router's agent reply *is* the answer
        st.markdown(f"💬 **{who}** replied")
        st.caption(escape_dollars(shorten(step.detail, 500)))


def escape_dollars(text: str) -> str:
    """Streamlit renders $...$ as LaTeX, which garbles answers with two prices on a line."""
    return text.replace("$", r"\$")


def render_sources(sources: list[dict]):
    if sources:
        links = " · ".join(f"[{source['label']}]({source['url']})" for source in sources)
        st.caption(f"Wikivoyage guides searched: {links}")


# ---------------------------------------------------------------- page

if "thread_id" not in st.session_state:
    new_conversation()

build_missing_data()
try:
    assistant = load_assistant(chat_model_name())
except Exception as err:  # e.g. a knowledge base that failed to build
    st.error(f"The travel assistant couldn't start: {err}")
    st.stop()

with st.sidebar:
    st.header("Settings")
    mode = st.radio(
        "How the agents work together", MODES, format_func=str.title, key="mode", on_change=new_conversation,
        captions=["A supervisor consults one or both agents, then writes the answer.",
                  "A router sends each question to exactly one agent."])
    show_steps = st.toggle("Show agent steps", value=True)
    st.button("New conversation", icon=":material/add_comment:", on_click=new_conversation, width="stretch")
    st.divider()
    db = assistant.hotel_db
    nights = " to ".join(f"{d:%b} {d.day}, {d.year}" for d in map(date.fromisoformat, (db["first_night"], db["last_night"])))
    st.markdown(
        "**What the assistant draws on**\n"
        f"- 📚 {assistant.kb_guides} Wikivoyage guides ({assistant.kb_chunks:,} sections)\n"
        f"- 🏨 {db['hotels']} places to stay in {len(db['cities'])} destinations, nights {nights}\n"
        "- 🌦️ Live weather from Open-Meteo")
    st.caption(f"Model: {assistant.model}. Room availability and prices are demo data, not live rates. "
               "Travel guides © Wikivoyage contributors, CC BY-SA 4.0.")

st.caption("Ask about destinations, things to do, the weather and where to stay, "
           "from Cartagena's old town to the Amazon.")

# The greeting stays at the top of every conversation, so earlier messages keep their place on the page
with st.chat_message("assistant"):
    st.markdown("¡Hola! I can tell you what to see and do across Colombia, check the live weather, "
                "and find places to stay with rooms on your dates. Try one of these:")
    columns = st.columns(2)
    for i, example in enumerate(EXAMPLES):
        columns[i % 2].button(example, key=f"example-{i}", on_click=queue_question, args=(example,),
                              width="stretch", wrap=True)

for entry in st.session_state.history:
    with st.chat_message(entry["role"]):
        if entry["role"] == "assistant":
            if show_steps and entry["steps"]:
                with st.expander(entry["label"], icon=":material/account_tree:"):
                    for step in entry["steps"]:
                        render_step(step, entry["content"])
            else:
                st.caption(entry["label"])
        st.markdown(escape_dollars(entry["content"]))
        if entry["role"] == "assistant":
            render_sources(entry["sources"])

question = st.chat_input("Ask about travel in Colombia…") or st.session_state.pop("queued_question", None)
if question:
    st.session_state.history.append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.markdown(escape_dollars(question))

    with st.chat_message("assistant"):
        status = st.status("Thinking…", expanded=show_steps)

        def on_step(step):
            status.update(label=progress_label(step), expanded=show_steps)  # update() collapses it otherwise
            if show_steps:
                with status:
                    render_step(step)

        try:
            turn = assistant.ask(question, st.session_state.thread_id, mode, on_step)
        except Exception as err:  # an API error shouldn't take the app down
            status.update(label="Something went wrong", state="error")
            answer = f"Sorry, I couldn't answer that ({type(err).__name__}: {err})."
            st.error(answer)
            st.session_state.history.append({"role": "assistant", "content": answer, "label": "Something went wrong",
                                             "steps": [], "sources": []})
            st.stop()
        label = done_label(turn.agents)
        status.update(label=label, state="complete", expanded=False)
        st.markdown(escape_dollars(turn.answer))
        render_sources(turn.sources)

    st.session_state.history.append({"role": "assistant", "content": turn.answer, "label": label,
                                     "steps": turn.steps, "sources": turn.sources})
