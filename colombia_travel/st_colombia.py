#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Run from this folder:  streamlit run st_colombia.py
"""Colombia Travel Assistant: a chat front end for the multi-agent travel assistant in assistant.py."""
import inspect
import json
import uuid
from datetime import date

import streamlit as st

st.set_page_config(page_title="Colombia Travel Assistant", page_icon="🇨🇴")

from config import (CHROMA_DIR, DB_PATH, OPENAI_URL, chat_model_name, endpoint_host, find_dotenv_file,  # noqa: E402
                    load_settings)
from css import CSS  # noqa: E402
from photos import ALL_PHOTOS, FOODS, PHOTOS, PLACES, card_html, hero_html, photo_for, postcard_html  # noqa: E402

AVATARS = {"assistant": "🦜", "user": "🧳"}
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

st.html(CSS)
st.html(hero_html())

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


def supported(element, **options) -> dict:
    """Only the options this Streamlit version has. Buttons got `wrap` in 1.63; the course server runs 1.57."""
    parameters = inspect.signature(element).parameters
    return {name: value for name, value in options.items() if name in parameters}


def new_conversation():
    st.session_state.thread_id = str(uuid.uuid4())
    st.session_state.history = []
    st.session_state.gallery_open = True


def fold_gallery():
    """Once the chat starts, the photo gallery folds away so the conversation stays in view."""
    st.session_state.gallery_open = False


def queue_question(question: str):
    st.session_state.queued_question = question
    fold_gallery()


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


def endpoint_advice(err: Exception, model: str) -> str:
    """What to do when the model server says 'no such model' (404) or rejects the key (401/403)."""
    status = getattr(err, "status_code", None)
    if status not in (401, 403, 404):
        return ""
    host, source = endpoint_host(), find_dotenv_file()
    where = f", set in `{source.parent.name}/{source.name}`" if source else ""
    fix = ("To use OpenAI, put a `.env` file in the app's folder containing `OPENAI_API_KEY=` and your key, and "
           f"`OPENAI_BASE_URL={OPENAI_URL}`, then restart the app. The app reads the `.env` nearest to it.")
    if status == 404 and host == "api.openai.com":
        return f"OpenAI has no model called `{model}`. Set `OPENAI_MODEL` to an OpenAI model such as `gpt-4.1`."
    if status == 404:
        return (f"The app is sending its questions to **{host}**{where}, which doesn't offer `{model}`. "
                f"That's usually another server's settings, such as the class LLM server's. {fix}")
    return f"**{host}**{where}{',' if where else ''} didn't accept the API key. {fix}"


def escape_dollars(text: str) -> str:
    """Streamlit renders $...$ as LaTeX, which garbles answers with two prices on a line."""
    return text.replace("$", r"\$")


def render_answer(answer: str, sources: list[dict], photo_key: str | None):
    """The answer under its postcard photo, then the photo credit and the guides searched."""
    photo = PHOTOS.get(photo_key) if photo_key else None
    if photo:
        st.html(postcard_html(photo))
    st.markdown(escape_dollars(answer))
    notes = [f"📷 {photo.credit_markdown()}"] if photo else []
    if sources:
        notes.append("Wikivoyage guides searched: " + " · ".join(f"[{s['label']}]({s['url']})" for s in sources))
    if notes:
        st.caption("  \n".join(notes))


def render_gallery():
    gallery = st.expander("Discover Colombia: places and food", icon="📸", key="gallery_open", on_change="rerun")
    if not gallery.open:
        return  # nothing to draw while it's folded
    with gallery:
        for tab, photos in zip(st.tabs(["🏙️ Places", "🍽️ Food"]), (PLACES, FOODS)):
            with tab:
                columns = st.columns(3)
                for i, photo in enumerate(photos):
                    with columns[i % 3]:
                        st.html(card_html(photo))
                        st.button(f"Ask about {photo.name}", key=f"ask-{photo.key}", on_click=queue_question,
                                  args=(photo.question,), type="tertiary", icon=":material/chat_bubble:")
        with st.popover("Photo credits", icon="📷", type="tertiary"):
            st.markdown("Photos from Wikimedia Commons, used under their licenses:\n\n"
                        + "\n".join(f"- {p.credit_markdown()}" for p in ALL_PHOTOS))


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
    st.caption(f"Model: {assistant.model} at {endpoint_host()}. Room availability and prices are demo data, not "
               "live rates. Travel guides © Wikivoyage contributors, CC BY-SA 4.0.")

# The greeting stays at the top of every conversation, so earlier messages keep their place on the page
with st.chat_message("assistant", avatar=AVATARS["assistant"]):
    st.markdown("¡Hola! I can tell you what to see, do and eat across Colombia, check the live weather, "
                "and find places to stay with rooms on your dates. Try one of these, or browse the photos:")
    columns = st.columns(2)
    for i, example in enumerate(EXAMPLES):
        columns[i % 2].button(example, key=f"example-{i}", on_click=queue_question, args=(example,),
                              width="stretch", **supported(st.button, wrap=True))
    render_gallery()

for entry in st.session_state.history:
    with st.chat_message(entry["role"], avatar=AVATARS[entry["role"]]):
        if entry["role"] == "user":
            st.markdown(escape_dollars(entry["content"]))
            continue
        if show_steps and entry["steps"]:
            with st.expander(entry["label"], icon=":material/account_tree:"):
                for step in entry["steps"]:
                    render_step(step, entry["content"])
        else:
            st.caption(entry["label"])
        render_answer(entry["content"], entry["sources"], entry.get("photo"))

question = (st.chat_input("Ask about travel in Colombia…", on_submit=fold_gallery)
            or st.session_state.pop("queued_question", None))
if question:
    st.session_state.history.append({"role": "user", "content": question})
    with st.chat_message("user", avatar=AVATARS["user"]):
        st.markdown(escape_dollars(question))

    with st.chat_message("assistant", avatar=AVATARS["assistant"]):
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
            if advice := endpoint_advice(err, assistant.model):
                answer += f"\n\n{advice}"
            st.error(answer)
            st.session_state.history.append({"role": "assistant", "content": answer, "label": "Something went wrong",
                                             "steps": [], "sources": [], "photo": None})
            st.stop()
        label = done_label(turn.agents)
        status.update(label=label, state="complete", expanded=False)
        photo = photo_for(question, turn.answer)
        render_answer(turn.answer, turn.sources, photo.key if photo else None)

    st.session_state.history.append({"role": "assistant", "content": turn.answer, "label": label,
                                     "steps": turn.steps, "sources": turn.sources,
                                     "photo": photo.key if photo else None})
