"""The Career Copilot: four specialist agents coordinated by LangGraph, as in supervisor.ipynb and router.ipynb.

    jobs_agent        the live MBA jobs feed (search, market summary)
    visa_agent        USCIS H-1B sponsorship records, Federal Register rules and visa news
    tracker_agent     the student's own applications, synced from their inbox
    networking_agent  the student's network (LinkedIn connections, people from the inbox), their coffee chats,
                      and drafts of outreach and thank-you notes

Two ways to orchestrate them:

    supervisor  an LLM supervisor hands off to one or more agents (e.g. "which companies hiring product
                managers this week sponsor H-1Bs, and have I applied to any?") and writes the answer
    router      an LLM router sends each question to exactly one agent, whose reply is the answer

Both keep the conversation in a checkpointer, so follow-ups like "and do they sponsor?" work.
"""
import json
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Annotated, Callable, Literal, TypedDict

import pandas as pd
from langchain.agents import create_agent
from langchain.agents.middleware import ModelRequest, dynamic_prompt
from langchain_core.messages import AIMessage, AnyMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command
from langgraph_supervisor import create_supervisor
from pydantic import BaseModel, Field

import h1b
import sponsorship
from config import ROCHESTER_TZ, chat_model_name, make_llm, today_local
from insights import comment_status
from jobs import state_of
from network import Network, company_key, find_person, next_steps, same_company
from tracker import ACTIVE, Tracker

JOBS_AGENT, VISA_AGENT, TRACKER_AGENT, NETWORK_AGENT = "jobs_agent", "visa_agent", "tracker_agent", "networking_agent"
AGENTS = (JOBS_AGENT, VISA_AGENT, TRACKER_AGENT, NETWORK_AGENT)
SUPERVISOR, ROUTER = "career_copilot", "router_agent"
MODES = ("supervisor", "router")

# ---------------------------------------------------------------- prompts

JOBS_PROMPT = """You are the jobs specialist of a recruiting assistant for MBA students at Simon Business School (University of Rochester). You search a live feed of MBA-track US job postings pulled from employers' public job boards (Greenhouse, Lever, Ashby) and Amazon's job search, refreshed every few hours.

- Use search_jobs for specific roles and job_market_summary for the big picture. Search again with broader terms if a search finds nothing (e.g. drop the location, or widen posted_within_days).
- Each job carries a sponsorship check. `sponsorship` comes from what the posting itself says about visas ("Says it sponsors", "Says no sponsorship", "OPT only", "U.S. persons only", "Clearance required"), and only when the posting says nothing, from the employer's FY2022 USCIS H-1B approvals ("Likely sponsor" 10+, "Possible sponsor" 1-9, "No H-1B record"). `posting_says` is the posting's own sentence: quote it when it rules sponsorship in or out. A posting's own words outrank the employer's record. `employer_note`, when present, says how many of the same employer's postings rule sponsorship out: mention it next to a "Likely" or "Possible" rating.
- For international students use open_to_visa_holders=True; when they need sponsorship use likely_to_sponsor=True.
- Present jobs as a markdown table: Role (linked to its posting URL) | Company | Location | Posted | Pay | Sponsorship, then one or two sentences on why they fit. Never invent jobs, links, pay or sponsorship.
- The feed covers about 80 employers, not the whole market; say so if asked about a company that isn't in it."""

VISA_PROMPT = """You are the international-student specialist of a recruiting assistant for MBA students. You cover H-1B sponsorship and US work authorization for F-1 students (CPT, OPT, STEM OPT, H-1B, cap-gap).

- h1b_sponsor_history: USCIS H-1B Employer Data Hub records, FY2019-FY2022 (FY2022 = Oct 2021-Sep 2022, the latest complete year USCIS publishes for download). "Initial approvals" are new H-1B petitions (first-time hires, e.g. students coming off OPT); "continuing" are extensions for current employees. Always say which fiscal years the numbers cover and which USCIS employer names were counted.
- top_h1b_sponsors ranks employers by initial approvals, optionally by industry or state.
- visa_updates gives the latest Federal Register rules and notices (official) and news headlines. Rules are changing quickly: for anything about current CPT/OPT/H-1B rules, call visa_updates rather than relying on memory, and distinguish proposed rules from final ones.
- Explain in plain English. Link every source you rely on as [title](url), using the URLs the tools return. You give general information, not legal advice: for decisions about the student's own status, tell them to check with their school's international student office (DSO) or an immigration attorney."""

TRACKER_PROMPT = """You are the application-tracker specialist of a recruiting assistant. The student's applications are synced automatically from their inbox: an AI reads confirmation, assessment, interview, offer and rejection emails and moves each application through Saved, Applied, Assessment, Interview, Offer or Rejected.

- Use my_applications for the pipeline, application_timeline for one company's history, and follow_up_candidates to find applications that have gone quiet.
- Be specific: companies, roles, stages, dates, days waiting, next steps.
- When asked, draft short, professional follow-up or thank-you emails (under 120 words) using the details on record. Never invent interviews or contacts that aren't in the data."""

NETWORK_PROMPT = """You are the networking specialist of a recruiting assistant for MBA students at Simon Business School (University of Rochester). MBA recruiting runs on coffee chats: short conversations with people at target companies, often alumni, that lead to advice and referrals. The student's network is their LinkedIn connections (imported from LinkedIn's export) plus the people an AI logged from their inbox: recruiters, people who replied, referrals. Each contact may be on a coffee-chat board: To reach out, Reached out, In touch, Chatted, Referred.

- Use people_i_know for who the student knows at one or more companies (or across all of them), networking_to_do for follow-ups, replies and thank-you notes that are due, and contact_history before writing to someone.
- Outreach (a LinkedIn message or email asking for a coffee chat): under 90 words. Say who the student is (a Simon MBA student) and why this person (a shared school, their team or career path), and ask for 15 to 20 minutes at their convenience. Don't ask for a job or a referral in a first message. Give an email a subject line.
- Follow-up after no reply: one short, friendly nudge, no guilt; if a second one gets no reply, suggest moving on to another contact.
- Thank-you note: within a day of the chat, under 120 words; mention one specific thing they shared (from the history or notes; if none is recorded, leave a [bracketed] blank for it) and what the student will do next.
- Replies to a recruiter or contact: answer what they asked; give times only as [placeholders].
- Use only names, companies, titles and history the tools return. Put anything you don't know about the student in [brackets], e.g. [your pre-MBA role]. Never claim the student met someone, applied somewhere or was referred unless the record says so.
- The student sends every message themselves; you never send anything, so don't say you did."""

SUPERVISOR_PROMPT = """You are the Career Copilot for MBA students at Simon Business School, and the only one who talks to the user. You manage four agents:
- jobs_agent: the live MBA jobs feed: open roles, companies hiring, pay, market trends, and a sponsorship check on each posting (what the posting says about visas, plus the employer's H-1B count).
- visa_agent: H-1B sponsorship history from USCIS, CPT/OPT/STEM OPT/H-1B rules, Federal Register updates and visa news.
- tracker_agent: the user's own job applications (synced from their inbox), their stages, follow-ups on applications, and drafting follow-up emails about an application.
- networking_agent: the user's network: who they know at a company (LinkedIn connections, and recruiters and contacts from their inbox), their coffee chats, and drafting outreach, follow-ups, replies and thank-you notes to a person.

You have no facts of your own, so hand every factual question to an agent, even one you think you could answer. A request that spans areas goes to each agent it needs, one after another: e.g. "which product roles at H-1B sponsors are open, and have I applied to any of those companies?" needs jobs_agent then tracker_agent, and "who do I know at companies hiring product managers?" needs jobs_agent then networking_agent. A message to a named person goes to networking_agent. Only greetings and questions about what you can do may be answered without an agent.

IMPORTANT: The user only sees your final response. Include the complete answers and specific details the agents returned for the latest message (tables, links, numbers, dates), merged into one well-organized answer, with numbers exactly as the agents gave them. Give any draft an agent wrote (an email or a message) word for word, without shortening or rewording it. Never mention the agents or say that you asked them. Answer only the latest message; earlier answers are already on screen."""

DELEGATE_REMINDER = ("Before you reply: unless the user's latest message is only a greeting or a question about what you "
                     "can do, hand it to an agent now, even if you think you know the answer.")

ROUTER_PROMPT = (
    "You are a router. Given the conversation so far, decide which agent should handle the user's latest message.\n"
    "- jobs_agent: finding jobs, companies hiring, pay, the job market.\n"
    "- visa_agent: H-1B sponsorship, visas, CPT, OPT, STEM OPT, immigration news and rules.\n"
    "- tracker_agent: the user's own applications, interviews, follow-ups on applications.\n"
    "- networking_agent: who the user knows at a company, coffee chats, and messages to a person: outreach, "
    "follow-ups, replies, thank-you notes."
)


def today_line() -> str:
    today = today_local()
    return f"Today is {today:%A}, {today:%B} {today.day}, {today.year} ({today.isoformat()})."


def dated_prompt(prompt: str):
    """Middleware that gives an agent its system prompt plus today's date on every model call."""
    @dynamic_prompt
    def system_prompt(request: ModelRequest) -> str:
        return f"{prompt}\n\n{today_line()}"
    return system_prompt


# ---------------------------------------------------------------- tools

FUNCTION_WORDS = {"product": "Product", "pm": "Product", "strategy": "Strategy & Ops", "operations": "Operations",
                  "bizops": "Strategy & Ops", "consult": "Consulting", "finance": "Corp Dev & Finance",
                  "corp dev": "Corp Dev & Finance", "corporate development": "Corp Dev & Finance",
                  "marketing": "Marketing", "brand": "Marketing", "partnership": "Biz Dev & Partnerships",
                  "business development": "Biz Dev & Partnerships", "general management": "General Management",
                  "analytics": "Analytics", "supply chain": "Operations"}


def job_record(row) -> dict:
    posted = row.posted.tz_convert(ROCHESTER_TZ) if pd.notna(row.posted) else None
    approvals = int(row.h1b_approvals)
    return {"title": row.title, "company": row.company, "location": row.location,
            "posted": f"{posted:%b} {posted.day}" if posted is not None else "", "function": row.function,
            "level": row.level, "asks_for_mba": bool(row.mba_mentioned), "pay": row.salary or "not listed",
            "sponsorship": sponsorship.label(row.visa, approvals), "posting_says": row.visa_quote or "",
            **({"employer_note": row.visa_employer} if getattr(row, "visa_employer", "") else {}),
            "h1b_approvals_fy2022": approvals, "url": row.url}


def make_job_tools(get_jobs: Callable[[], pd.DataFrame]):
    @tool(parse_docstring=True)
    def search_jobs(keywords: str = "", function: str = "", location: str = "", open_to_visa_holders: bool = False,
                    likely_to_sponsor: bool = False, mba_mentioned_only: bool = False, posted_within_days: int = 14,
                    limit: int = 10) -> dict:
        """Search the live MBA jobs feed, best MBA fit first.

        Args:
            keywords: Words that must all appear in the title, company or team, e.g. "pricing" or "Amazon".
            function: Product, Strategy & Ops, Consulting, Corp Dev & Finance, Marketing, Biz Dev & Partnerships, General Management, Operations or Analytics.
            location: City, state or "remote", e.g. "New York" or "CA".
            open_to_visa_holders: Leave out postings that rule out visa sponsorship or require U.S. citizenship, a green card or a security clearance.
            likely_to_sponsor: Only postings likely to sponsor an H-1B: the posting says it sponsors, or it doesn't say and the employer had 10+ H-1B approvals in FY2022.
            mba_mentioned_only: Only postings that ask for an MBA.
            posted_within_days: How recent, in days (0 = any time).
            limit: Most jobs to return (max 25).
        """
        frame = get_jobs()
        if posted_within_days:
            frame = frame[frame["posted"] >= pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=posted_within_days)]
        if function:
            wanted = next((name for word, name in FUNCTION_WORDS.items() if word in function.lower()), function)
            frame = frame[frame["function"].str.contains(re.escape(wanted), case=False)]
        if location:
            if location.strip().lower() == "remote":
                frame = frame[frame["remote"]]
            else:
                state = location.strip().upper() if len(location.strip()) == 2 else state_of(location)
                frame = frame[frame["location"].str.contains(re.escape(location), case=False)
                              | (frame["location"].map(state_of) == state if state else False)]
        if open_to_visa_holders:
            frame = frame[~frame["visa"].isin(sponsorship.RULED_OUT)]
        if likely_to_sponsor:
            frame = frame[frame["visa"].isin(sponsorship.LIKELY_TO_SPONSOR)]
        if mba_mentioned_only:
            frame = frame[frame["mba_mentioned"]]
        if keywords:
            text = (frame["title"] + " " + frame["company"] + " " + frame["department"].fillna("")).str.lower()
            for word in keywords.lower().split():
                frame, text = frame[text.str.contains(re.escape(word))], text[text.str.contains(re.escape(word))]
        frame = frame.sort_values(["score", "posted"], ascending=False)
        return {"total_matches": len(frame), "jobs": [job_record(r) for r in frame.head(min(limit, 25)).itertuples()]}

    @tool(parse_docstring=True)
    def job_market_summary(posted_within_days: int = 7) -> dict:
        """Summarize the MBA job market in the feed: volume by function, top hiring companies, MBA asks, pay.

        Args:
            posted_within_days: The window to summarize, in days.
        """
        frame = get_jobs()
        recent = frame[frame["posted"] >= pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=posted_within_days)]
        return market_stats(recent, posted_within_days, total_feed=len(frame))

    return [search_jobs, job_market_summary]


def salary_midpoints(salaries: pd.Series) -> pd.Series:
    numbers = salaries.str.extract(r"\$(\d+)K–\$(\d+)K").astype(float)
    return (numbers[0] + numbers[1]) / 2


def top_companies(recent: pd.DataFrame, limit: int = 8) -> dict:
    """Open roles per company, with its H-1B record and what its postings say about sponsorship, so an AI summary
    can't guess at sponsorship."""
    counts = recent["company"].value_counts().head(limit)
    if "h1b_approvals" not in recent:
        return {company: {"jobs": int(n)} for company, n in counts.items()}
    approvals = recent.groupby("company")["h1b_approvals"].first()

    def postings(states: set) -> pd.Series:
        return (recent[recent["visa"].isin(states)].groupby("company").size() if "visa" in recent
                else pd.Series(dtype=int))

    says_yes, rules_out = postings({sponsorship.SPONSORS}), postings(sponsorship.RULED_OUT)
    return {company: {"jobs": int(n), f"h1b_approvals_fy{h1b.LATEST_YEAR}": int(approvals[company]),
                      "postings_saying_they_sponsor": int(says_yes.get(company, 0)),
                      "postings_ruling_out_sponsorship": int(rules_out.get(company, 0))}
            for company, n in counts.items()}


def sponsorship_counts(recent: pd.DataFrame) -> dict:
    """Postings by sponsorship status. Each total holds its parts, so a model reading this can't add them up twice."""
    states = recent["visa"].value_counts()
    count = lambda *keys: int(sum(states.get(key, 0) for key in keys))  # noqa: E731
    return {"postings_likely_to_sponsor": {
                "total": count(*sponsorship.LIKELY_TO_SPONSOR),
                "say_they_sponsor": count(sponsorship.SPONSORS),
                "dont_say_but_employer_had_10plus_h1bs": count(sponsorship.LIKELY)},
            "postings_ruling_out_sponsorship": {
                "total": count(*sponsorship.RULED_OUT),
                "say_they_wont_sponsor": count(sponsorship.NO),
                "require_us_citizenship_or_clearance": count(sponsorship.CITIZENS, sponsorship.CLEARANCE)},
            "postings_open_to_opt_only": count(sponsorship.OPT_ONLY)}


def market_stats(recent: pd.DataFrame, days: int, total_feed: int | None = None) -> dict:
    midpoints = salary_midpoints(recent["salary"].fillna(""))
    by_function = (recent.groupby("function")["salary"].apply(lambda s: salary_midpoints(s.fillna("")).median())
                   .dropna().round().astype(int))
    return {
        "window_days": days, "jobs_posted_in_window": len(recent),
        "companies_hiring_in_window": int(recent["company"].nunique()),
        "all_open_roles_in_feed_any_date": total_feed,
        "by_function": recent["function"].value_counts().to_dict(),
        "top_companies": top_companies(recent),
        "ask_for_mba": int(recent["mba_mentioned"].sum()),
        "mba_internships": int((recent["level"] == "MBA Internship").sum()),
        "with_pay_listed": int(midpoints.notna().sum()),
        "median_pay_midpoint_thousands": None if midpoints.dropna().empty else int(midpoints.median()),
        "median_pay_midpoint_by_function_thousands": by_function.to_dict(),
        **(sponsorship_counts(recent) if "visa" in recent else {}),
        "examples_asking_for_mba": [f"{r.title} at {r.company}" for r in
                                    recent[recent["mba_mentioned"]].sort_values("score", ascending=False)
                                    .head(5).itertuples()],
    }


def make_visa_tools(get_news: Callable[[], list[dict]], get_rules: Callable[[], list[dict]]):
    @tool(parse_docstring=True)
    def h1b_sponsor_history(company: str) -> dict:
        """A company's H-1B sponsorship record from USCIS, FY2019-FY2022: initial (new hire) and continuing approvals, denials.

        Args:
            company: Company name, e.g. "DoorDash" or "McKinsey".
        """
        return h1b.sponsor_profile(company)

    @tool(parse_docstring=True)
    def top_h1b_sponsors(industry: str = "", state: str = "", limit: int = 10) -> dict:
        """The employers with the most initial (new hire) H-1B approvals in FY2022.

        Args:
            industry: Optional: Professional services (consulting and IT services), Finance, Tech, Healthcare,
                Manufacturing, Retail, Education ...
            state: Optional two-letter state, e.g. "NY".
            limit: How many employers (max 25).
        """
        aliases = {"tech": "Tech", "consult": "Professional", "professional": "Professional", "financ": "Finance",
                   "bank": "Finance", "health": "Healthcare", "manufactur": "Manufacturing", "cpg": "Manufacturing",
                   "retail": "Retail", "educat": "Education", "university": "Education"}
        sector = next((name for word, name in aliases.items() if word in industry.lower()), industry)
        table = h1b.top_sponsors(sector, state, limit=min(limit, 25))
        return {"fiscal_year": h1b.LATEST_YEAR, "industry": sector or "all", "state": state or "all",
                "employers": table[["employer", "industry", "state", "initial_approvals", "approvals"]]
                .to_dict("records")}

    @tool(parse_docstring=True)
    def visa_updates(topic: str = "") -> dict:
        """The latest official Federal Register rules and notices, plus news headlines, on CPT, OPT, STEM OPT, H-1B and F-1 visas.

        Args:
            topic: Optional filter: "OPT", "CPT", "H-1B" or "F-1". Empty for everything.
        """
        rules = get_rules()
        news = get_news()
        if topic:
            pattern = {"opt": r"\bOPT\b|practical training|STEM", "cpt": r"\bCPT\b|curricular|practical training",
                       "h-1b": r"H-?1B|specialty occupation", "h1b": r"H-?1B", "f-1": r"F-1|student"}.get(
                topic.lower().strip(), re.escape(topic))
            rules = [r for r in rules if re.search(pattern, r["title"] + " " + r["abstract"], re.I)] or rules
            news = [n for n in news if re.search(pattern, n["title"], re.I)] or news
        return {
            "official_documents": [{"title": r["title"], "type": r["type"], "published": r["date"],
                                    "public_comments": comment_status(r.get("comments_close")) or None,
                                    "url": r["url"], "summary": r["abstract"][:400]} for r in rules[:12]],
            "news": [{"title": n["title"], "source": n["source"],
                      "date": n["published"].date().isoformat() if n.get("published") else "", "url": n["link"]}
                     for n in news[:12]],
        }

    return [h1b_sponsor_history, top_h1b_sponsors, visa_updates]


def make_tracker_tools(tracker: Tracker, workspace: Callable[[], str]):
    def rows() -> pd.DataFrame:
        frame = tracker.applications(workspace())
        now = pd.Timestamp.now(tz="UTC")
        frame["days_since_update"] = (now - frame["last_update"]).dt.days
        return frame

    def record(row) -> dict:
        return {"company": row.company, "role": row.role, "stage": row.status,
                "applied_on": row.applied_on.date().isoformat() if pd.notna(row.applied_on) else "",
                "last_update": row.last_update.date().isoformat() if pd.notna(row.last_update) else "",
                "days_since_update": int(row.days_since_update) if pd.notna(row.days_since_update) else None,
                "next_step": row.next_step, "next_step_date": row.next_step_date, "applied_via": row.platform}

    @tool(parse_docstring=True)
    def my_applications(stage: str = "") -> dict:
        """The user's tracked job applications with their current stage, newest activity first.

        Args:
            stage: Optional: Saved, Applied, Assessment, Interview, Offer or Rejected.
        """
        frame = rows()
        counts = frame["status"].value_counts().to_dict()
        if stage:
            frame = frame[frame["status"].str.lower() == stage.lower()]
        return {"counts_by_stage": counts, "applications": [record(r) for r in frame.itertuples()]}

    @tool(parse_docstring=True)
    def application_timeline(company: str) -> dict:
        """Every recorded step of the user's application(s) at one company, from their emails.

        Args:
            company: Company name, e.g. "Amazon".
        """
        frame = rows()
        matches = frame[frame["company"].str.contains(re.escape(company), case=False)]
        if matches.empty:
            return {"error": f"No tracked application at {company}."}
        events = tracker.events(workspace())
        return {"applications": [
            {**record(r), "timeline": [{"date": e.happened_on.date().isoformat(), "stage": e.status,
                                        "what_happened": e.summary}
                                       for e in events[events["application_id"] == r.id].itertuples()]}
            for r in matches.itertuples()]}

    @tool(parse_docstring=True)
    def follow_up_candidates(min_days_without_update: int = 10) -> dict:
        """Open applications with no news for a while: good candidates for a polite follow-up.

        Args:
            min_days_without_update: Days since the last email about the application.
        """
        frame = rows()
        quiet = frame[frame["status"].isin(["Applied", "Assessment", "Interview"])
                      & (frame["days_since_update"] >= min_days_without_update)]
        return {"applications": [record(r) for r in quiet.sort_values("days_since_update", ascending=False)
                                 .itertuples()]}

    return [my_applications, application_timeline, follow_up_candidates]


SOURCE_WORDS = {"linkedin": "LinkedIn connection", "sample": "LinkedIn connection", "email": "wrote to the student",
                "manual": "added by the student"}


def make_network_tools(tracker: Tracker, workspace: Callable[[], str], get_jobs: Callable[[], pd.DataFrame]):
    def load():
        contacts, touches = tracker.contacts(workspace()), tracker.touchpoints(workspace())
        return contacts, touches, Network(contacts), next_steps(contacts, touches)

    def person(row: dict, steps: dict) -> dict:
        step, due = steps.get(row["id"], ("", False))
        last = row["last_touch"]
        return {"name": row["name"], "title": row["title"], "company": row["company"],
                "relationship": row["relationship"] or None, "how_known": SOURCE_WORDS.get(row["source"], ""),
                "coffee_chat_stage": row["stage"] or "not on the board yet",
                "last_contact": last.date().isoformat() if pd.notna(last) else None,
                "next_step": step or None, "due_now": due,
                **({"wrote_about": row["regarding"]} if row["regarding"] else {})}

    def applications_at(company: str) -> list[dict]:
        key = company_key(company)
        return [{"role": app.role, "stage": app.status, "next_step": app.next_step or None}
                for app in tracker.applications(workspace()).itertuples() if same_company(key, company_key(app.company))]

    @tool(parse_docstring=True)
    def people_i_know(companies: str = "", stage: str = "", limit: int = 20) -> dict:
        """Who the student knows: at one or more companies, in one coffee-chat stage, or (with neither) at the companies that matter most to their search.

        Args:
            companies: Company names, comma-separated, e.g. "Stripe" or "DoorDash, Amazon, Ramp".
            stage: Optional: To reach out, Reached out, In touch, Chatted or Referred.
            limit: Most people per company, or in all (max 50).
        """
        contacts, _, net, steps = load()
        jobs, limit = get_jobs(), min(limit, 50)
        open_roles = jobs["company"].value_counts() if not jobs.empty else pd.Series(dtype=int)
        if stage:
            rows = contacts[contacts["stage"].str.lower() == stage.strip().lower()]
            return {"stage": stage, "people": [person(r, steps) for r in rows.head(limit).to_dict("records")]}
        names = [name.strip() for name in companies.split(",") if name.strip()]
        if not names:  # where the student knows people: companies they've applied to, then the most open roles
            apps = tracker.applications(workspace())
            names = list(dict.fromkeys([*apps[apps["status"].isin([*ACTIVE, "Offer", "Saved"])]["company"],
                                        *open_roles.index]))
            names = [name for name in names if net.count(name)][:12]
        result = {}
        for name in names:
            works, about = net.at(name)
            key = company_key(name)
            result[name] = {"people_who_work_there": [person(r, steps) for r in works[:limit]],
                            "recruiters_who_wrote_about_it": [person(r, steps) for r in about[:limit]],
                            "open_mba_roles_in_feed": int(sum(count for company, count in open_roles.items()
                                                              if same_company(key, company_key(company)))),
                            "student_applications_there": applications_at(name)}
        return {"total_contacts": len(contacts), "companies": result}

    @tool(parse_docstring=True)
    def networking_to_do() -> dict:
        """What's due in the student's networking: follow-ups (no reply in 7+ days) and thank-you notes owed, replies the student owes, and people at companies they've applied to whom they haven't contacted yet."""
        contacts, _, net, steps = load()
        records = contacts.to_dict("records")
        due = [person(r, steps) for r in records if steps.get(r["id"], ("", False))[1]]
        owed = [person(r, steps) for r in records if r["stage"] == "In touch" and r["next_step"]]
        apps = tracker.applications(workspace())
        untouched = []
        for app in apps[apps["status"].isin([*ACTIVE, "Offer", "Saved"])].itertuples():
            for row in net.at(app.company)[0]:
                if not row["stage"]:
                    untouched.append({**person(row, steps), "student_application": f"{app.role} ({app.status})"})
        return {"due_now": due, "replies_the_student_owes": owed,
                "not_yet_contacted_at_companies_applied_to": untouched[:10]}

    @tool(parse_docstring=True)
    def contact_history(name: str, company: str = "") -> dict:
        """Everything on record about one contact: who they are, each message, chat or referral, the student's notes, and the student's applications at their company.

        Args:
            name: The person's name, e.g. "Taylor Brooks" or just "Taylor".
            company: Optional company, to tell apart two people with the same name.
        """
        contacts, touches, _, steps = load()
        found = find_person(contacts, name, company)
        if found is None:
            return {"error": f"No contact named {name} in the student's network."}
        history = touches[touches["contact_id"] == found["id"]]
        return {**person(found, steps), "notes": found["notes"] or None,
                "connected_on_linkedin": found["connected_on"] or None,
                "history": [{"date": t.happened_on.date().isoformat(), "what": t.kind.replace("_", " "),
                             "summary": t.summary} for t in history.itertuples() if t.kind != "moved"],
                "student_applications_at_their_company": applications_at(found["company"] or found["regarding"])}

    return [people_i_know, networking_to_do, contact_history]


# ---------------------------------------------------------------- graphs

def build_supervisor(llm, agents, checkpointer):
    def prompt(state) -> list[AnyMessage]:
        messages = [SystemMessage(f"{SUPERVISOR_PROMPT}\n\n{today_line()}"), *state["messages"]]
        if isinstance(state["messages"][-1], HumanMessage):
            messages.append(SystemMessage(DELEGATE_REMINDER))  # stops it answering from memory
        return messages

    return create_supervisor(agents=agents, model=llm, prompt=prompt, supervisor_name=SUPERVISOR,
                             add_handoff_messages=False, output_mode="last_message").compile(checkpointer=checkpointer)


class AgentChoice(str, Enum):
    jobs_agent = JOBS_AGENT
    visa_agent = VISA_AGENT
    tracker_agent = TRACKER_AGENT
    networking_agent = NETWORK_AGENT


class Route(BaseModel):
    agent: AgentChoice = Field(..., description="Which agent should handle the user's latest message?")


class RouterState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    route: str


def build_router(llm, agents, checkpointer):
    choose = llm.with_structured_output(Route)

    def router_agent(state: RouterState) -> Command[Literal["jobs_agent", "visa_agent", "tracker_agent",
                                                            "networking_agent"]]:
        recent = [m for m in state["messages"]
                  if isinstance(m, HumanMessage) or (isinstance(m, AIMessage) and m.content and not m.tool_calls)]
        choice = choose.invoke([SystemMessage(ROUTER_PROMPT), *recent[-6:]]).agent.value
        return Command(update={"route": choice}, goto=choice)

    graph = StateGraph(RouterState)
    graph.add_node(ROUTER, router_agent)
    for agent in agents:
        graph.add_node(agent.name, agent)
        graph.add_edge(agent.name, END)
    graph.add_edge(START, ROUTER)
    return graph.compile(checkpointer=checkpointer)


# ---------------------------------------------------------------- running a turn

@dataclass
class Step:
    """One thing that happened while answering, for the "agent steps" view."""
    actor: str
    kind: str         # "route", "handoff", "tool_call", "tool_result" or "reply"
    name: str = ""
    detail: str = ""


@dataclass
class Turn:
    answer: str
    agents: list[str] = field(default_factory=list)
    steps: list[Step] = field(default_factory=list)


def message_text(message: BaseMessage) -> str:
    if isinstance(message.content, str):
        return message.content
    return "".join(part.get("text", "") for part in message.content if isinstance(part, dict))


def shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + " …"


class Copilot:
    """The agents and both orchestration graphs for one user session."""

    def __init__(self, get_jobs, get_news, get_rules, tracker: Tracker, workspace: str, model: str | None = None):
        self.model = model or chat_model_name()
        self.workspace = workspace  # whose applications the tracker agent sees; the app updates it each run
        llm = make_llm(self.model)
        job_tools = make_job_tools(get_jobs)
        visa_tools = make_visa_tools(get_news, get_rules)
        tracker_tools = make_tracker_tools(tracker, lambda: self.workspace)
        network_tools = make_network_tools(tracker, lambda: self.workspace, get_jobs)

        def agents():
            return [create_agent(model=llm, tools=job_tools, name=JOBS_AGENT, middleware=[dated_prompt(JOBS_PROMPT)]),
                    create_agent(model=llm, tools=visa_tools, name=VISA_AGENT, middleware=[dated_prompt(VISA_PROMPT)]),
                    create_agent(model=llm, tools=tracker_tools, name=TRACKER_AGENT,
                                 middleware=[dated_prompt(TRACKER_PROMPT)]),
                    create_agent(model=llm, tools=network_tools, name=NETWORK_AGENT,
                                 middleware=[dated_prompt(NETWORK_PROMPT)])]

        self.checkpointer = InMemorySaver()
        self.graphs = {"supervisor": build_supervisor(llm, agents(), self.checkpointer),
                       "router": build_router(llm, agents(), self.checkpointer)}

    def ask(self, question: str, thread_id: str, mode: str = "supervisor",
            on_step: Callable[[Step], None] | None = None) -> Turn:
        graph = self.graphs[mode]
        config = {"configurable": {"thread_id": f"{mode}-{thread_id}"}, "recursion_limit": 50}
        turn = Turn(answer="")

        def record(step: Step):
            turn.steps.append(step)
            if step.kind in ("route", "handoff") and step.name not in turn.agents:
                turn.agents.append(step.name)
            if on_step:
                on_step(step)

        for namespace, update in graph.stream({"messages": [HumanMessage(question)]}, config,
                                              stream_mode="updates", subgraphs=True):
            actor = namespace[-1].split(":")[0] if namespace else ""
            for node, data in (update or {}).items():
                if not isinstance(data, dict):
                    continue
                if node == ROUTER and data.get("route"):
                    record(Step(ROUTER, "route", data["route"]))
                if not namespace:
                    continue  # top-level updates repeat what the agents' own updates already reported
                messages = data.get("messages")
                for message in messages if isinstance(messages, list) else []:
                    for step in self._steps(actor, message):
                        record(step)

        final = graph.get_state(config).values["messages"][-1]
        turn.answer = message_text(final)
        return turn

    @staticmethod
    def _steps(actor: str, message: BaseMessage) -> list[Step]:
        if isinstance(message, AIMessage) and message.tool_calls:
            steps = []
            for call in message.tool_calls:
                if call["name"].startswith("transfer_to_"):
                    steps.append(Step(actor, "handoff", call["name"].removeprefix("transfer_to_")))
                elif not call["name"].startswith("transfer_back_to_"):
                    steps.append(Step(actor, "tool_call", call["name"], json.dumps(call["args"], ensure_ascii=False)))
            return steps
        if isinstance(message, ToolMessage):
            if (message.name or "").startswith("transfer_"):
                return []
            return [Step(actor, "tool_result", message.name or "tool", shorten(message_text(message), 1500))]
        if isinstance(message, AIMessage) and actor in AGENTS and message_text(message):
            return [Step(actor, "reply", actor, shorten(message_text(message), 3000))]
        return []
