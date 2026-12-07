"""🤖 Career Copilot: a chat over the jobs feed, sponsorship data, the user's tracker and their network, with four
agents coordinated by a LangGraph supervisor (or router)."""
import json
import uuid

import streamlit as st

from app_data import ensure_demo_synced, federal_register, job_feed, tracker, visa_news, workspace
from config import endpoint_host
from copilot import MODES, Copilot, shorten
from ui import escape_dollars, page_header, supported

AVATARS = {"assistant": ":material/auto_awesome:", "user": ":material/person:"}
AGENT_NAMES = {"career_copilot": "Supervisor", "router_agent": "Router", "jobs_agent": "Jobs agent",
               "visa_agent": "Visa & sponsorship agent", "tracker_agent": "Tracker agent",
               "networking_agent": "Networking agent"}
TOOL_PROGRESS = {"search_jobs": "Searching the jobs feed…", "job_market_summary": "Summarizing the job market…",
                 "h1b_sponsor_history": "Checking USCIS H-1B records…", "top_h1b_sponsors": "Ranking H-1B sponsors…",
                 "visa_updates": "Reading the latest rules and news…", "my_applications": "Opening your tracker…",
                 "application_timeline": "Reading the application's history…",
                 "follow_up_candidates": "Finding applications that went quiet…",
                 "people_i_know": "Checking who you know…", "networking_to_do": "Finding follow-ups and thank-yous due…",
                 "contact_history": "Reading your history with them…"}
EXAMPLES = [
    "Which product manager roles posted this week are likely to sponsor an H-1B?",
    "What changed for OPT and CPT this fall, and what should I do about it?",
    "Does DoorDash sponsor H-1B visas, and have I applied there? Where does it stand?",
    "Which of my applications need a follow-up? Draft one for the oldest.",
    "Who do I know at companies hiring for strategy & operations this week?",
    "What networking is due? Draft the most urgent message.",
]
EXAMPLE_ICONS = [":material/work:", ":material/school:", ":material/domain:", ":material/edit_note:",
                 ":material/group:", ":material/handshake:"]


def architecture_dot() -> str:
    return """digraph {
  rankdir=TB; bgcolor="transparent"; node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=10,
  color="#001E5F", fillcolor="#EDF2FF", fontcolor="#001E5F"]; edge [color="#697691"];
  user [label="🧑‍💼 Student", fillcolor="#FFD82B", color="#E0B800"];
  sup [label="Supervisor LLM\\n(or Router)", fillcolor="#001E5F", fontcolor="white"];
  jobs [label="Jobs agent"]; visa [label="Visa agent"]; trk [label="Tracker agent"];
  net [label="Networking agent"];
  t1 [label="search_jobs\\njob_market_summary", shape=note, fillcolor="white"];
  t2 [label="h1b_sponsor_history\\ntop_h1b_sponsors\\nvisa_updates", shape=note, fillcolor="white"];
  t3 [label="my_applications\\napplication_timeline\\nfollow_up_candidates", shape=note, fillcolor="white"];
  t4 [label="people_i_know\\nnetworking_to_do\\ncontact_history", shape=note, fillcolor="white"];
  user -> sup; sup -> jobs; sup -> visa; sup -> trk; sup -> net; jobs -> t1; visa -> t2; trk -> t3; net -> t4;
}"""


def new_conversation():
    st.session_state.chat_thread = str(uuid.uuid4())
    st.session_state.chat_history = []


def queue_question(question: str):
    st.session_state.copilot_queue = question


def get_copilot() -> Copilot:
    if "copilot" not in st.session_state:
        feed, store = job_feed(), tracker()
        # plain callables (no Streamlit calls inside), since the agents run their tools on worker threads
        st.session_state.copilot = Copilot(feed.jobs, visa_news, federal_register, store, workspace=workspace())
    copilot = st.session_state.copilot
    copilot.workspace = workspace()  # follow the inbox the session is connected to
    return copilot


def progress_label(step) -> str:
    if step.kind in ("route", "handoff"):
        return f"Asking the {AGENT_NAMES.get(step.name, step.name).lower()}…"
    if step.kind == "tool_call":
        return TOOL_PROGRESS.get(step.name, "Working…")
    if step.kind == "reply":
        return "Putting the answer together…"
    return "Reading the results…"


def done_label(agents: list[str]) -> str:
    if not agents:
        return "Answered directly"
    return "Answered with the " + " and the ".join(AGENT_NAMES.get(a, a).lower() for a in agents)


def render_step(step, answer: str = ""):
    who = AGENT_NAMES.get(step.actor, step.actor)
    if step.kind in ("route", "handoff"):
        st.markdown(f"🧭 **{who}** → {AGENT_NAMES.get(step.name, step.name)}")
    elif step.kind == "tool_call":
        st.markdown(f"🔧 **{who}** calls `{step.name}`")
        args = json.loads(step.detail)
        if args:
            st.code(", ".join(f"{key}={value!r}" for key, value in args.items()), language=None, wrap_lines=True)
    elif step.kind == "tool_result":
        st.code(shorten(step.detail, 600), language=None, wrap_lines=True)
    elif step.kind == "reply" and step.detail.strip() != answer.strip():
        st.markdown(f"💬 **{who}** replied")
        st.caption(escape_dollars(shorten(step.detail, 500)))


def render():
    if "chat_thread" not in st.session_state:
        new_conversation()
    st.html(page_header("Career Copilot", "Ask anything about your search. Four AI agents (jobs, visas and "
                        "sponsorship, your tracker, and your network) work from the same live data as the dashboards, "
                        "coordinated by a LangGraph supervisor or router.", "4 agents ready", "blue", "smart_toy"))

    with st.container(border=True, key="card-controls"):
        controls = st.columns([2.2, 1.3, 1.2], vertical_alignment="center")
        mode = controls[0].radio("How the agents work together", MODES, format_func=str.title, horizontal=True,
                                 key="copilot_mode", on_change=new_conversation,
                                 captions=["A supervisor consults one or more agents, then answers.",
                                           "A router sends each question to exactly one agent."])
        show_steps = controls[1].toggle("Show agent steps", value=True)
        controls[2].button("New conversation", icon=":material/add_comment:", on_click=new_conversation,
                           width="stretch")
    with st.expander("How the Copilot works", icon=":material/account_tree:"):
        left, right = st.columns([1, 1.2], gap="large")
        left.graphviz_chart(architecture_dot())
        right.markdown(
            "- **Supervisor** (`langgraph_supervisor.create_supervisor`): an LLM reads the question, hands it to one "
            "agent, then another if needed (*\"which roles at sponsors are open, and have I applied?\"* uses jobs, "
            "then tracker), and writes one answer from their results.\n"
            "- **Router** (a `StateGraph` with a structured-output router node): one agent per question; faster and "
            "cheaper, but can't combine agents.\n"
            "- Each agent is a LangChain `create_agent` with its own prompt and tools over the live data: the jobs "
            "feed with each posting's sponsorship check, USCIS H-1B records, the Federal Register and news, your "
            "inbox-synced tracker, and your network (LinkedIn connections plus the people your inbox brought in). "
            "The networking agent drafts outreach and thank-you notes; you send them yourself.\n"
            "- A checkpointer keeps the conversation, so follow-ups like *\"do they sponsor?\"* work.")

    with st.chat_message("assistant", avatar=AVATARS["assistant"]):
        st.markdown("Hi! I can search this week's MBA jobs, check any employer's H-1B record, explain what's changing "
                    "with CPT, OPT and H-1B, work with your tracked applications, and help you network: who you know "
                    "where, and what to write to them. Try one of these:")
        columns = st.columns(2)
        for i, example in enumerate(EXAMPLES):
            columns[i % 2].button(example, key=f"example-{i}", icon=EXAMPLE_ICONS[i], on_click=queue_question,
                                  args=(example,), width="stretch", **supported(st.button, wrap=True))

    for entry in st.session_state.chat_history:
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
            st.markdown(escape_dollars(entry["content"]))

    question = st.chat_input("Ask about jobs, sponsorship, OPT/CPT, your applications or your network…") \
        or st.session_state.pop("copilot_queue", None)
    if not question:
        st.caption(f"Model: {get_copilot().model} at {endpoint_host()}")
        return
    st.session_state.chat_history.append({"role": "user", "content": question})
    with st.chat_message("user", avatar=AVATARS["user"]):
        st.markdown(escape_dollars(question))
    with st.chat_message("assistant", avatar=AVATARS["assistant"]):
        if st.session_state.inbox_mode == "demo" and not st.session_state.get("demo_synced"):
            with st.spinner("Reading Jordan's demo inbox first…"):  # opened before the Tracker, which reads it
                ensure_demo_synced()
        status = st.status("Thinking…", expanded=show_steps)

        def on_step(step):
            status.update(label=progress_label(step), expanded=show_steps)
            if show_steps:
                with status:
                    render_step(step)

        try:
            turn = get_copilot().ask(question, st.session_state.chat_thread, mode, on_step)
        except Exception as err:  # an API error shouldn't take the app down
            status.update(label="Something went wrong", state="error")
            answer = f"Sorry, I couldn't answer that ({type(err).__name__}: {err})."
            st.error(answer)
            st.session_state.chat_history.append({"role": "assistant", "content": answer,
                                                  "label": "Something went wrong", "steps": []})
            return
        label = done_label(turn.agents)
        status.update(label=label, state="complete", expanded=False)
        st.markdown(escape_dollars(turn.answer))
    st.session_state.chat_history.append({"role": "assistant", "content": turn.answer, "label": label,
                                          "steps": turn.steps})
