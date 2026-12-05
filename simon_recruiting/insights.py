"""Short AI-written summaries for the dashboards: the week's MBA job market, and what changed for
international students. Each is one LLM call over data the app already has, grounded in it."""
import json
import re
from datetime import date

from langchain_core.messages import HumanMessage, SystemMessage

from config import make_llm, today_local

JOBS_BRIEF_PROMPT = """You write a 3-bullet "this week in MBA recruiting" brief for MBA students at the University of Rochester's Simon Business School, from job-feed statistics. Each bullet is one sentence starting with a bold 2-4 word label, citing specific numbers and company names from the data. Cover: where the volume is (functions, companies), a standout opportunity type (e.g. roles that ask for an MBA, MBA internships, pay ranges), and one practical tip that follows from the data. Use only the data given. Every count covers the last window_days days, except all_open_roles_in_feed_any_date: never present that as the window's total. Mention sponsorship only through the numbers given: postings likely to sponsor and postings ruling sponsorship out, each a total with its parts (a part is inside its total, never add it on), postings open to OPT only, and employers' H-1B approvals (from USCIS for fiscal year 2022: write "in FY2022", never "last year"; a track record, not a promise). Never say a particular role offers sponsorship unless the data says its posting does. No preamble."""

VISA_BRIEF_PROMPT = """You brief international MBA students (F-1 visa holders) on what changed recently for CPT, OPT, STEM OPT and H-1B, from official Federal Register documents and news headlines. Today is {today}.

Write 5 bullets, most important first, in this order:
1. One bullet for each official document marked "Names students: yes" (they come first in the list). These directly affect F-1 students, so never leave one out.
2. Then the biggest H-1B changes (the lottery, fees, entry restrictions) and rules for workers after graduation, since most graduates move to H-1B.
3. A court ruling or major development from the headlines, if one changes things for students.
Mention green card (PERM) rules only if there's room after those, and don't write bullets about things that haven't changed. Each bullet: a bold 2-5 word label, then one or two plain-English sentences on what happened and what it means for a student, ending with its source number(s) in brackets like [2].

Rules for accuracy:
- Prefer the official documents for what a rule says, and describe its scope exactly as its summary does.
- Each official document says whether its text names students (F-1, OPT, STEM OPT or practical training). When it doesn't, never say it applies to F-1 students, OPT or STEM OPT: say who it covers in the summary's own words (e.g. "certain EAD categories"), and at most note what it would mean for a graduate who later holds that status, such as an H-1B worker.
- Use headlines for court rulings and reactions, and say "reportedly" when only a headline supports a claim.
- A proposed rule is not in effect yet. Each document states whether its comment period is open or closed as of today; repeat that status, and never call a closed comment period open.
- Don't speculate beyond the sources or give legal advice. No preamble."""


def jobs_brief(stats: dict) -> str:
    llm = make_llm(fast=True, temperature=0.3)
    reply = llm.invoke([SystemMessage(JOBS_BRIEF_PROMPT), HumanMessage(json.dumps(stats, default=str))])
    return reply.content


STUDENT_WORDS = re.compile(r"\bF-1\b|\bstudents?\b|practical training|\bOPT\b|\bSTEM\b|\bacademic\b", re.I)


def comment_status(closes: str | None) -> str:
    """Spelled out for the model, which shouldn't have to compare dates itself."""
    if not closes:
        return ""
    day, today = date.fromisoformat(closes), today_local()
    if day < today:
        return f"Comment period closed on {day:%B} {day.day}, {day.year}"
    return f"Comment period open until {day:%B} {day.day}, {day.year} ({(day - today).days} days left)"


def names_students(rule: dict) -> str:
    """Checked in code, so the model can't stretch a rule about 'certain categories' to cover students."""
    text = f"{rule['title']} {rule.get('abstract', '')}"
    return ("Names students: yes" if STUDENT_WORDS.search(text)
            else "Names students: no (don't say it applies to F-1 students, OPT or STEM OPT)")


def visa_brief(rules: list[dict], headlines: list[dict]) -> tuple[str, list[dict]]:
    """The brief, and the numbered sources it cites."""
    rules = sorted(rules[:12], key=lambda r: not STUDENT_WORDS.search(f"{r['title']} {r.get('abstract', '')}"))
    sources = [{"title": r["title"], "url": r["url"], "label": f"Federal Register · {r['type']} · {r['date']}",
                "detail": r["abstract"][:600],
                "notes": "; ".join(filter(None, [names_students(r), comment_status(r.get("comments_close"))]))}
               for r in rules]
    sources += [{"title": h["title"], "url": h["link"],
                 "label": f"{h['source']} · {h['date']}" if h.get("date") else h["source"], "detail": ""}
                for h in headlines[:20]]
    numbered = "\n".join(f"[{i}] {s['label']}: {s['title']}" + (f"\n    {s['detail']}" if s["detail"] else "")
                         + (f"\n    {s['notes']}" if s.get("notes") else "")
                         for i, s in enumerate(sources, 1))
    llm = make_llm(temperature=0.1)  # the stronger model: accuracy matters here, and the brief is cached for hours
    reply = llm.invoke([SystemMessage(VISA_BRIEF_PROMPT.format(today=today_local().isoformat())),
                        HumanMessage(numbered)])
    return reply.content, sources
