"""AI email triage for the application tracker: a LangGraph router, like router.ipynb, over the inbox.

    email ──► router ──► new_application   (confirmation: who, which role, where, which platform)
                    ├──► status_update     (assessment, interview, offer or rejection: who, what's next, and
                    │         │             the recruiter who signed it)
                    │         └──► interview_prep  (an interview invitation: a prep pack for it, written from
                    │                              the company's news, the posting and its H-1B record)
                    ├──► networking        (a recruiter's outreach, a contact's reply, a referral: who, where
                    │                       they work, what's next)
                    └──► ignore            (newsletters, job alerts, career-center events, anything else)

The router LLM classifies each email with structured output; the specialist node it picks extracts the
details that kind of email carries. The graph returns a decision, and tracker.Tracker.apply_decision()
writes it to the database, in the order the emails arrived: an application moves, or a contact is logged,
and an interview's prep pack is kept with its application.

A keyword pre-filter (inbox.looks_job_related) skips emails that can't be about an application or
networking, so the LLM only reads the ones that might be.
"""
import logging
from typing import Literal, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from pydantic import BaseModel, Field

from config import make_llm, today_local
from inbox import looks_job_related
from interview_prep import write_prep

ROUTES = ("new_application", "status_update", "networking", "ignore")

ROUTER_PROMPT = """You triage an MBA student's inbox for their job-application and networking tracker. Classify the email:
- application_received: the employer or a job site confirms the student applied (e.g. "Thank you for applying", "Your application was sent to ...", "We received your application").
- assessment: an online assessment, case exercise, game-based test, HireVue or other recorded video interview, or skills test to complete.
- interview: an invitation to schedule or attend a live interview (phone screen, video, on-site, superday, final round).
- offer: a job offer, or a call to discuss an offer.
- rejection: the employer is not moving forward, the role is filled or closed, or the application was withdrawn.
- networking: a person writing to the student one to one about their career, outside an application's own steps: a recruiter or headhunter reaching out about a role, an alum or other contact replying to the student or agreeing to a coffee chat or informational interview, an introduction, or a referral.
- other_job: job-related but none of the above: job alerts and recommendations, career-center events, reminders to finish an application, mass mailings.
- not_job: anything else (newsletters, shopping, school, personal).
Judge by what the email says happened, not just keywords: "we'd love to see you apply" is other_job, not application_received, unless a named person wrote it to the student personally (then networking)."""

APPLICATION_PROMPT = """Extract the application this confirmation email is about. Use the hiring company, not the job site: for "Your application was sent to Wegmans" via LinkedIn, the company is Wegmans and the platform LinkedIn. Copy the job title as written. Leave a field empty if the email doesn't say."""

STATUS_PROMPT = """This email moves a job application forward or ends it ({category}). Extract the hiring company (not the scheduling or assessment tool), the job title if stated, and what happens next. Today is {today}. Give next_step_date as YYYY-MM-DD only if the email states a date or deadline. If a person signed the email (not a team, e.g. "Priya, Recruiting, DoorDash"), give their name and title. Leave a field empty if the email doesn't say."""

NETWORKING_PROMPT = """A person wrote to an MBA student about their career: a recruiter's outreach, a reply to the student's coffee-chat request, an introduction or a referral. Extract who they are and what happens next, so the student's networking tracker can log them. Today is {today}. Use the name they sign with, in full if the email shows it. company is where the person works; regarding_company is the company of the role they wrote about, when that's a different company (a headhunter writing about a client's role). Leave a field empty if the email doesn't say."""


class Route(BaseModel):
    category: Literal["application_received", "assessment", "interview", "offer", "rejection", "networking",
                      "other_job", "not_job"]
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
    contact_name: str = Field("", description="The person who signed the email, e.g. 'Priya'; empty if a team or "
                                              "no-reply address signed it")
    contact_title: str = Field("", description="That person's title or team as signed, e.g. 'Recruiting'")


class ContactDetails(BaseModel):
    name: str = Field(description="The person's name as signed, in full if the email shows it, e.g. 'Casey Kim'")
    company: str = Field("", description="Where the person works, e.g. 'Duolingo' or 'Talent Partners'")
    title: str = Field("", description="Their job title or team, e.g. 'Senior Manager, Business Operations'")
    relationship: str = Field("", description="'Recruiter' for a recruiter or headhunter; 'Simon alum' if they say "
                                              "they went to Simon; otherwise empty")
    kind: Literal["outreach", "reply", "introduction", "referral", "other"] = Field(
        description="outreach: they're reaching out first; reply: they answer the student's message; introduction: "
                    "they introduce the student to someone; referral: they referred the student for a role")
    regarding_company: str = Field("", description="The company of the role or opportunity the email is about, if "
                                                   "any, e.g. 'Veeva Systems'")
    regarding_role: str = Field("", description="That role's title, if stated")
    next_step: str = Field("", description="What the student should do next, in a few words, e.g. 'Send a calendar "
                                           "invite for Tuesday 11:00 ET' or 'Reply if interested'")
    summary: str = Field(description="One line for the contact's history, e.g. 'Agreed to a 20-minute chat about "
                                     "the BizOps team'")


class TriageState(TypedDict, total=False):
    email: dict
    route: str
    category: str
    reason: str
    details: dict
    prep: dict  # an interview invitation's prep pack (interview_prep.write_prep)


def render(message: dict) -> str:
    return (f"From: {message['sender']}\nDate: {message['received'][:10]}\nSubject: {message['subject']}\n\n"
            f"{message['body'][:4000]}")


def build_triage_graph(llm=None, research=None):
    """The router graph. Each run takes {"email": {...}} and returns the route, category, reason and details, and for
    an interview invitation a prep pack. research(company, role) gathers what a pack is written from
    (interview_prep.research); without it, the router writes none."""
    writer = (llm or make_llm(fast=True, temperature=0.3)) if research else None  # the prep packs' writer
    llm = llm or make_llm(fast=True, temperature=0)
    classify = llm.with_structured_output(Route)
    extract_application = llm.with_structured_output(ApplicationDetails)
    extract_status = llm.with_structured_output(StatusDetails)
    extract_contact = llm.with_structured_output(ContactDetails)

    def router(state: TriageState) -> Command[Literal["new_application", "status_update", "networking", "ignore"]]:
        message = state["email"]
        if not looks_job_related(message):  # the keyword pre-filter: no LLM call needed
            return Command(update={"route": "ignore", "category": "not_job",
                                   "reason": "No job or networking words in the email (keyword pre-filter)"},
                           goto="ignore")
        decision = classify.invoke([SystemMessage(ROUTER_PROMPT), HumanMessage(render(message))])
        route = {"application_received": "new_application", "networking": "networking", "other_job": "ignore",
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

    def networking(state: TriageState) -> dict:
        prompt = NETWORKING_PROMPT.format(today=today_local().isoformat())
        details = extract_contact.invoke([SystemMessage(prompt), HumanMessage(render(state["email"]))])
        return {"details": details.model_dump()}

    def ignore(state: TriageState) -> dict:
        return {"details": {}}

    def interview_prep(state: TriageState) -> dict:
        """An interview invitation: the router also writes the student a prep pack for it."""
        details = state.get("details") or {}
        company, role = (details.get("company") or "").strip(), (details.get("role") or "").strip()
        if not company:
            return {}
        try:
            return {"prep": write_prep(writer, render(state["email"]), company, role, research(company, role))}
        except Exception as err:  # the email is still filed, without a prep pack (see app_data.read_emails)
            logging.getLogger(__name__).warning("Interview prep for %s failed: %s: %s", company,
                                                type(err).__name__, err)
            return {"prep": {"failed": f"{type(err).__name__}: {err}"[:300]}}

    graph = StateGraph(TriageState)
    graph.add_node("router", router)
    graph.add_node("new_application", new_application)
    graph.add_node("status_update", status_update)
    graph.add_node("networking", networking)
    graph.add_node("ignore", ignore)
    graph.add_edge(START, "router")
    for route in ROUTES:
        if not (route == "status_update" and research):
            graph.add_edge(route, END)
    if research:
        graph.add_node("interview_prep", interview_prep)
        graph.add_conditional_edges(
            "status_update", lambda state: "interview_prep" if state.get("category") == "interview" else END,
            ["interview_prep", END])
        graph.add_edge("interview_prep", END)
    return graph.compile()


def triage(graph, messages: list[dict], max_concurrency: int = 6) -> list[dict]:
    """Run the router over several emails at once (the LLM calls run in parallel). Returns one decision per
    email, in the same order; an email whose LLM call failed gets route 'error'. An interview invitation's
    decision carries its prep pack under 'prep'."""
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
            decisions.append({**{key: result.get(key, "") for key in ("route", "category", "reason", "details")},
                              "prep": result.get("prep") or {}})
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
  networking [label="Contact\\nextractor"];
  ignore [label="Ignore"];
  prep [label="✍️ Interview prep writer\\n(news · posting · H-1B record)"];
  tracker [label="🗂️ Tracker\\n(SQLite)", shape=cylinder, fillcolor="#FFFFFF"];
  inbox -> prefilter -> router;
  router -> new_application [label="confirmation"];
  router -> status_update [label="assessment · interview\\noffer · rejection"];
  router -> networking [label="recruiter outreach\\nreplies · referrals"];
  router -> ignore [label="alerts · events\\nnot job"];
  new_application -> tracker [label="create"];
  status_update -> prep [label="interview"];
  prep -> tracker [label="prep pack"];
  status_update -> tracker [label="move stage,\\nlog the recruiter"];
  networking -> tracker [label="log the contact"];
  ignore -> tracker [label="log", style=dashed];
}"""
