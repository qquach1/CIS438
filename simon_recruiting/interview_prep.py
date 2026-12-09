"""Interview prep packs. When the email router reads an interview invitation (email_agent.py), it also writes the
student a short prep pack for that application: what's in the news about the company, what the role asks for, the
questions likely to come up, talking points for "Why this company?" and, for international students, how to answer
"Will you need sponsorship?" with the employer's H-1B record in hand.

It's written from what research() gathers: recent Google News headlines about the company, its posting in the app's
job feed (or a similar one), and USCIS's record of its H-1B petitions. Two LLM calls write it at once, each half of
it, which takes about half the time of one. The model cites headlines by number and code turns the numbers into
links, so every link in a pack is a real headline."""
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

import pandas as pd
import requests
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableParallel
from pydantic import BaseModel, Field

import h1b
import news
from build_h1b_data import employer_key
from config import today_local

PREP_PROMPT = """You help an MBA student at the University of Rochester's Simon Business School prepare for a job interview, on the day the invitation arrives. Write your part of a short prep pack (the fields asked for) from the sources given: the invitation, recent headlines about {company} (numbered), a job posting from {company} if one was found, and USCIS's record of {company}'s H-1B petitions. Today is {today}. Keep every item short.
- interview: what this interview is, from the invitation, in under ten words (e.g. "Final-round superday: three interviews and a case").
- news: the 2-3 headlines most worth knowing walking in, by their numbers, each with why it matters for this role in one sentence of under 25 words. Skip headlines that aren't about {company}'s business; give none if no headline is.
- why_company: 2-3 talking points for "Why {company}?", one sentence of under 25 words each, grounded in what the company does, the posting, or a headline about something the student could be excited to work on (never a breach, lawsuit or other bad news). No generic praise, and never cite a headline by its number.
- sponsorship_answer: what an F-1 student can say when asked "Will you now or in the future require visa sponsorship?", in their own voice, in 1-2 sentences. Honest and direct: yes, in the future. Then say they can start without it: OPT lets them work for up to three years in all with the STEM OPT extension (which Simon's STEM-designated MBA option qualifies for), and they would need an H-1B after that.
- sponsorship_tip: one sentence on what {company}'s H-1B record, exactly as given, says about how routine sponsoring is for them, and how that should shape the answer.
- role_asks: 3-4 things the role asks for, a few words each, in the posting's own terms: from the posting if it's for this role; from a similar posting, only what this role would share with it; with no posting, what this kind of role usually asks for. Not generic traits like "communication skills".
- questions: 4 questions likely in this interview's format (a case, behavioral questions, product sense, or the company's own principles if the invitation names them), each with a tip on how to approach it in under 15 words.
Use only facts from the sources: never invent numbers, names or events. Plain sentences, no preamble."""


class NewsPoint(BaseModel):
    source: int = Field(description="The headline's number, as listed")
    takeaway: str = Field(description="Why it matters for this interview, in one short sentence")


class Question(BaseModel):
    question: str = Field(description="A question likely to come up in this interview")
    tip: str = Field(description="How to approach it, in under 15 words")


class CompanyHalf(BaseModel):
    """What a prep pack says about the company and the interview."""
    interview: str = Field(description="What this interview is, in under ten words")
    news: list[NewsPoint] = Field(description="The 2-3 headlines most worth knowing, by number; none if no headline "
                                              "is about the company's business")
    why_company: list[str] = Field(description="2-3 talking points for 'Why this company?', one sentence each")
    sponsorship_answer: str = Field(description="What to say when asked 'Will you need sponsorship?', in the "
                                                "student's own voice")
    sponsorship_tip: str = Field(description="What the company's H-1B record means for that answer, in one sentence")


class RoleHalf(BaseModel):
    """What a prep pack says about the role."""
    role_asks: list[str] = Field(description="3-4 things the role asks for, a few words each")
    questions: list[Question] = Field(description="4 questions likely in this interview")


# ---------------------------------------------------------------- what a pack is written from

NEWS_HOURS = 6
_news: dict[str, tuple[float, list[dict]]] = {}  # company -> (when fetched, its headlines)
_news_lock = threading.Lock()


def company_news(company: str) -> list[dict]:
    """The company's headlines of the last 30 days, fetched at most every few hours: a final round's pack, written
    soon after the first round's, reuses them. An outage keeps the last ones, or none."""
    key = employer_key(company)
    with _news_lock:
        cached = _news.get(key)
    if cached and time.time() - cached[0] < NEWS_HOURS * 3600:
        return cached[1]
    try:
        headlines = news.google_news(f'"{company}"', days=30, limit=10, timeout=8)
    except (requests.RequestException, ET.ParseError):
        return cached[1] if cached else []
    with _news_lock:
        _news[key] = (time.time(), headlines)
    return headlines


def find_posting(jobs: pd.DataFrame | None, company: str, role: str) -> dict | None:
    """The company's posting in the job feed with the title closest to the role: the role's own ('same') or, failing
    that, a similar one ('Associate Manager, Strategy & Operations' for 'Associate, Strategy & Operations')."""
    if jobs is None or jobs.empty or not role.strip():
        return None
    from rapidfuzz import fuzz
    theirs = jobs[jobs["company"].map(employer_key) == employer_key(company)]
    if theirs.empty:
        return None
    scores = theirs["title"].map(lambda title: fuzz.token_sort_ratio(str(title).lower(), role.lower()))
    if scores.max() < 80:
        return None
    best = theirs.loc[scores.idxmax()]
    return {"title": str(best["title"]), "url": str(best.get("url") or ""),
            "description": str(best.get("description") or ""), "same": bool(scores.max() >= 95)}


def h1b_record(company: str) -> dict:
    """USCIS's record of the company's H-1B petitions: the numbers for the card, and a sentence for the prompt."""
    profile = h1b.sponsor_profile(company)
    if not profile.get("found"):
        return {"found": False, "text": profile.get("note", "No H-1B record found.")}
    year, total, new = (profile["latest_fiscal_year"], profile["total_approvals_latest"],
                        profile["initial_approvals_latest"])
    by_year = ", ".join(f"FY{y}: {v['initial_approvals'] + v['continuing_approvals']:,}"
                        for y, v in sorted(profile["by_year"].items()))
    return {"found": True, "year": year, "approvals": total, "new_hires": new, "tier": h1b.sponsor_tier(total),
            "text": f"{total:,} H-1B approvals in fiscal year {year}, {new:,} of them for new hires (initial "
                    f"approvals). Approvals by fiscal year: {by_year}."}


def research(company: str, role: str = "", jobs=None) -> dict:
    """Everything a prep pack is written from. jobs() returns the job feed, where the posting is looked up."""
    return {"headlines": company_news(company), "posting": find_posting(jobs() if jobs else None, company, role),
            "h1b": h1b_record(company)}


# ---------------------------------------------------------------- writing it

def day(when) -> str:
    return f"{when:%b} {when.day}" if when else ""


def write_prep(llm, invitation: str, company: str, role: str, facts: dict) -> dict:
    """The prep pack, as kept with the application. llm is a chat model; it writes both halves at once."""
    headlines, posting, record = facts["headlines"], facts["posting"], facts["h1b"]
    listed = "\n".join(f"[{i}] {h['title']} ({h['source']}{', ' + day(h.get('published')) if h.get('published') else ''})"
                       for i, h in enumerate(headlines, 1))
    sources = (f"Role: {role or 'not stated'}\n\nThe invitation:\n{invitation}\n\n"
               f"Recent headlines about {company} (Google News, last 30 days):\n{listed or '(none found)'}\n\n"
               + (f"{'The job posting' if posting['same'] else 'A similar posting, not this role'} ({company}: "
                  f"{posting['title']}):\n{posting['description']}\n\n" if posting
                  else "The job posting: not in the app's job feed.\n\n")
               + f"USCIS H-1B record for {company}: {record['text']}")
    messages = [SystemMessage(PREP_PROMPT.format(company=company, today=today_local().isoformat())),
                HumanMessage(sources)]
    halves = RunnableParallel(company=llm.with_structured_output(CompanyHalf),
                              role=llm.with_structured_output(RoleHalf)).invoke(messages)
    about, job = halves["company"], halves["role"]
    picked, used = [], set()
    for point in about.news:  # the model names headlines by number; the links come from the headlines themselves
        if 1 <= point.source <= len(headlines) and point.source not in used:
            used.add(point.source)
            headline = headlines[point.source - 1]
            picked.append({"title": headline["title"], "link": headline["link"], "source": headline["source"],
                           "date": day(headline.get("published")), "takeaway": point.takeaway.strip()})
    return {"company": company, "role": role, "interview": about.interview.strip(), "news": picked[:3],
            "why_company": [point.strip() for point in about.why_company if point.strip()][:3],
            "sponsorship_answer": about.sponsorship_answer.strip(), "sponsorship_tip": about.sponsorship_tip.strip(),
            "h1b": {key: value for key, value in record.items() if key != "text"},
            "role_asks": [item.strip() for item in job.role_asks if item.strip()][:4],
            "questions": [question.model_dump() for question in job.questions][:4],
            "posting": {key: posting[key] for key in ("title", "url", "same")} if posting else None,
            "written_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
