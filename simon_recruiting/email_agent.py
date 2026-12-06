"""AI email triage for the application tracker: a LangGraph router, like router.ipynb, over the inbox.

    email ──► router ──► new_application   (confirmation: who, which role, where, which platform)
                    ├──► status_update     (assessment, interview, offer or rejection: who, what's next)
                    └──► ignore            (newsletters, job alerts, recruiter outreach, anything else)

The router LLM classifies each email with structured output; the specialist node it picks extracts the
details that kind of email carries. The graph returns a decision, and tracker.Tracker.apply_decision()
writes it to the database, in the order the emails arrived.

A keyword pre-filter (inbox.looks_job_related) skips emails that can't be about an application, so
the LLM only reads the ones that might be.
"""
from typing import Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from pydantic import BaseModel, Field

from config import make_llm, today_local
from inbox import looks_job_related

ROUTES = ("new_application", "status_update", "ignore")

ROUTER_PROMPT = """You triage an MBA student's inbox for their job-application tracker. Classify the email:
- application_received: the employer or a job site confirms the student applied (e.g. "Thank you for applying", "Your application was sent to ...", "We received your application").
- assessment: an online assessment, case exercise, game-based test, HireVue or other recorded video interview, or skills test to complete.
- interview: an invitation to schedule or attend a live interview (phone screen, video, on-site, superday, final round).
- offer: a job offer, or a call to discuss an offer.
- rejection: the employer is not moving forward, the role is filled or closed, or the application was withdrawn.
- other_job: job-related but none of the above: job alerts and recommendations, recruiter outreach about a role the student hasn't applied to, networking, career-center events, reminders to finish an application.
- not_job: anything else (newsletters, shopping, school, personal).
Judge by what the email says happened, not just keywords: "we'd love to see you apply" is other_job, not application_received."""

APPLICATION_PROMPT = """Extract the application this confirmation email is about. Use the hiring company, not the job site: for "Your application was sent to Wegmans" via LinkedIn, the company is Wegmans and the platform LinkedIn. Copy the job title as written. Leave a field empty if the email doesn't say."""

STATUS_PROMPT = """This email moves a job application forward or ends it ({category}). Extract the hiring company (not the scheduling or assessment tool), the job title if stated, and what happens next. Today is {today}. Give next_step_date as YYYY-MM-DD only if the email states a date or deadline. Leave a field empty if the email doesn't say."""


class Route(BaseModel):
    category: Literal["application_received", "assessment", "interview", "offer", "rejection", "other_job",
                      "not_job"]
    reason: str = Field(description="One short sentence on why, quoting the email's key phrase")


class ApplicationDetails(BaseModel):
    company: str = Field(description="Hiring company, e.g. 'DoorDash'")
    role: str = Field("", description="Job title as written in the email")
    location: str = Field("", description="Job location if stated")
    platform: str = Field("", description="Where the student applied: LinkedIn, Indeed, Handshake, Greenhouse, "
                                          "Workday, company website ... if the email shows it")
    summary: str = Field(description="One line for the timeline, e.g. 'Application received via LinkedIn'")


class StatusDetails(BaseModel):
    company: str = Field(description="Hiring company")
    role: str = Field("", description="Job title if stated")
    next_step: str = Field("", description="What the student should do next, e.g. 'Schedule a 30-minute phone "
                                           "screen' or 'Complete the HireVue by Friday'; empty for a rejection")
    next_step_date: str = Field("", description="YYYY-MM-DD of an interview or deadline, if stated")
    summary: str = Field(description="One line for the timeline, e.g. 'Invited to a final-round superday'")


class TriageState(TypedDict, total=False):
    email: dict
    route: str
    category: str
    reason: str
    details: dict


def render(message: dict) -> str:
    return (f"From: {message['sender']}\nDate: {message['received'][:10]}\nSubject: {message['subject']}\n\n"
            f"{message['body'][:4000]}")


def build_triage_graph(llm=None):
    """The router graph. Each run takes {"email": {...}} and returns the route, category, reason and details."""
    llm = llm or make_llm(fast=True, temperature=0)
    classify = llm.with_structured_output(Route)
    extract_application = llm.with_structured_output(ApplicationDetails)
    extract_status = llm.with_structured_output(StatusDetails)

    def router(state: TriageState) -> Command[Literal["new_application", "status_update", "ignore"]]:
        message = state["email"]
        if not looks_job_related(message):  # the keyword pre-filter: no LLM call needed
            return Command(update={"route": "ignore", "category": "not_job",
                                   "reason": "No job-application words in the email (keyword pre-filter)"},
                           goto="ignore")
        decision = classify.invoke([SystemMessage(ROUTER_PROMPT), HumanMessage(render(message))])
        route = {"application_received": "new_application", "other_job": "ignore",
                 "not_job": "ignore"}.get(decision.category, "status_update")
        return Command(update={"route": route, "category": decision.category, "reason": decision.reason},
                       goto=route)

    def new_application(state: TriageState) -> dict:
        details = extract_application.invoke([SystemMessage(APPLICATION_PROMPT), HumanMessage(render(state["email"]))])
        return {"details": details.model_dump()}

    def status_update(state: TriageState) -> dict:
        prompt = STATUS_PROMPT.format(category=state["category"].replace("_", " "), today=today_local().isoformat())
        details = extract_status.invoke([SystemMessage(prompt), HumanMessage(render(state["email"]))])
        return {"details": details.model_dump()}

    def ignore(state: TriageState) -> dict:
        return {"details": {}}

    graph = StateGraph(TriageState)
    graph.add_node("router", router)
    graph.add_node("new_application", new_application)
    graph.add_node("status_update", status_update)
    graph.add_node("ignore", ignore)
    graph.add_edge(START, "router")
    for route in ROUTES:
        graph.add_edge(route, END)
    return graph.compile()


def triage(graph, messages: list[dict], max_concurrency: int = 6) -> list[dict]:
    """Run the router over several emails at once (the LLM calls run in parallel). Returns one decision per
    email, in the same order; an email whose LLM call failed gets route 'error'."""
    if not messages:
        return []
    results = graph.batch([{"email": m} for m in messages], config={"max_concurrency": max_concurrency},
                          return_exceptions=True)
    decisions = []
    for result in results:
        if isinstance(result, Exception):
            decisions.append({"route": "error", "category": "", "reason": f"{type(result).__name__}: {result}",
                              "details": {}})
        else:
            decisions.append({key: result.get(key, "") for key in ("route", "category", "reason", "details")})
    return decisions


def graph_dot() -> str:
    """The router as a Graphviz diagram for the app's 'How it works' panel."""
    return """digraph {
  rankdir=LR; bgcolor="transparent"; node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=11,
  color="#001E5F", fillcolor="#EDF2FF", fontcolor="#001E5F"];
  edge [color="#697691", fontcolor="#697691", fontname="Helvetica", fontsize=9];
  inbox [label="📬 New email", fillcolor="#FFD82B", color="#E0B800"];
  prefilter [label="Keyword\\npre-filter"];
  router [label="🧭 Router LLM\\n(structured output)", fillcolor="#001E5F", fontcolor="white"];
  new_application [label="New application\\nextractor"];
  status_update [label="Status update\\nextractor"];
  ignore [label="Ignore"];
  tracker [label="🗂️ Tracker\\n(SQLite)", shape=cylinder, fillcolor="#FFFFFF"];
  inbox -> prefilter -> router;
  router -> new_application [label="confirmation"];
  router -> status_update [label="assessment · interview\\noffer · rejection"];
  router -> ignore [label="alerts · outreach\\nnot job"];
  new_application -> tracker [label="create"];
  status_update -> tracker [label="move stage"];
  ignore -> tracker [label="log", style=dashed];
}"""
