"""Does a job posting rule visa sponsorship in or out? Its own words, combined with the employer's H-1B record.

Postings say it in many ways: "We do sponsor visas!", "This role is not eligible for visa sponsorship,
including H-1B transfers", "must be authorized to work in the U.S. without current or future sponsorship",
"An active TS/SCI clearance", "must be a U.S. Person" (export control). The check has two steps:

1. Rules pick out the sentences about visas and work authorization: "sponsor" next to visa words or a
   negation, "authorized to work", U.S. citizenship or U.S.-person status, security clearances, OPT, H-1B.
   They skip equal-opportunity boilerplate, E-Verify notices, sanctioned-country export rules, notes to
   agencies and the other meanings of "sponsor" (events, executive sponsors, clinical trials, benefits).
   Most postings have no such sentence: sponsorship is "not stated". This runs before the feed cuts
   descriptions to 1,500 characters, because these sentences are usually near the end.
2. An AI model (the fast model, at temperature 0) reads those sentences and returns a verdict and the
   sentence it rests on, which is checked against the posting. Boilerplate shared by many postings is read
   once. Without an API key, or if a call fails, the rules give the verdict instead.

status() then combines the posting's verdict with the employer's FY2022 H-1B approvals: a posting's own
"no" overrides the employer's track record, which only speaks for postings that don't say. Those also get
employer_note(), when other postings from the same employer in the feed rule sponsorship out.
"""
import os
import re
from collections.abc import Iterable
from typing import Literal

import pandas as pd
from pydantic import BaseModel, Field

from config import make_llm

# ---------------------------------------------------------------- verdicts and statuses

# What a posting says. When several sentences apply, the first in this order wins.
CLEARANCE, CITIZENS, OPT_ONLY, NO, SPONSORS, UNCLEAR, NOT_STATED = (
    "clearance", "citizens_only", "opt_only", "no_sponsorship", "sponsors", "unclear", "not_stated")
VERDICTS = (CLEARANCE, CITIZENS, OPT_ONLY, NO, SPONSORS, UNCLEAR, NOT_STATED)

# What the app shows: the verdict combined with the employer's H-1B record, best for a visa holder first.
LIKELY, POSSIBLE, UNKNOWN = "likely", "possible", "unknown"
STATUSES = {SPONSORS: ("Says it sponsors", "green"), LIKELY: ("Likely sponsor", "green"),
            OPT_ONLY: ("OPT only", "violet"), POSSIBLE: ("Possible sponsor", "gold"), UNKNOWN: ("Unknown", "gray"),
            NO: ("Says no sponsorship", "red"), CITIZENS: ("U.S. persons only", "red"),
            CLEARANCE: ("Clearance required", "red")}
RULED_OUT = {NO, CITIZENS, CLEARANCE}
LIKELY_TO_SPONSOR = {SPONSORS, LIKELY}
FROM_RECORD = {LIKELY, POSSIBLE, UNKNOWN}  # the posting doesn't say, so the employer's H-1B record decides


def status(verdict: str, approvals: int) -> str:
    """A posting's sponsorship status: what it says, or, if it doesn't say, the employer's H-1B record."""
    if verdict in (SPONSORS, OPT_ONLY, NO, CITIZENS, CLEARANCE):
        return verdict
    return LIKELY if approvals >= 10 else POSSIBLE if approvals >= 1 else UNKNOWN


def rank(state: str) -> int:
    """0 for the best status for a visa holder; ruled-out postings last."""
    return list(STATUSES).index(state) if state in STATUSES else len(STATUSES)


def label(state: str, approvals: int) -> str:
    """'Says no sponsorship', 'Likely sponsor · 1,234 H-1Bs', 'No H-1B record'..."""
    if state in (LIKELY, POSSIBLE):
        return f"{STATUSES[state][0]} · {approvals:,} H-1B{'s' if approvals != 1 else ''}"
    return "No H-1B record" if state == UNKNOWN else STATUSES.get(state, ("Unknown", ""))[0]


def employer_note(company: str, ruled_out: int, postings: int) -> str:
    """'10 of the 20 Affirm postings in the feed rule out sponsorship', when at least a quarter of them do.

    Employers often mark only some roles (entry-level consulting, client service, government work) as not
    sponsored, so this is context for a posting that doesn't say, not a verdict on it. One cleared role among
    30 says little about the other 29, so below a quarter it's left out."""
    if not ruled_out or ruled_out * 4 < postings:
        return ""
    verb = "rules" if ruled_out == 1 else "rule"
    return f"{ruled_out} of the {postings} {company} postings in the feed {verb} out sponsorship"


def explain(state: str, verdict: str, approvals: int, note: str = "") -> str:
    """Why a posting has its status, in one sentence. `note` is employer_note() for a posting that doesn't say."""
    said = {SPONSORS: "The posting says the employer sponsors visas",
            OPT_ONLY: "The posting says it won't sponsor an H-1B, but candidates on OPT or STEM OPT may apply",
            NO: "The posting says it doesn't, or may not, sponsor visas for this role",
            CITIZENS: "The posting requires U.S. citizenship, a green card or U.S.-person status (e.g. export control)",
            CLEARANCE: "The posting requires a U.S. security clearance, which only U.S. citizens can hold"}
    if state in said:
        return said[state] + "."
    silent = ("The posting mentions work authorization but doesn't rule sponsorship in or out" if verdict == UNCLEAR
              else "The posting doesn't mention sponsorship")
    record = (f"the employer had {approvals:,} H-1B approval{'s' if approvals != 1 else ''} in FY2022 (USCIS)"
              if approvals else "the employer has no H-1B approvals on record for FY2022 (USCIS)")
    if note:
        record += f"{', but' if approvals else ', and'} {note}"
    return f"{silent}; {record}."


# ---------------------------------------------------------------- 1. the sentences about work authorization

I = re.I
SENTENCE_END = re.compile(r"(?<=[.!?])[\"'”’)\]]*\s+(?=[\"'“‘(\[]?[A-Z0-9])")
NOT_AN_END = re.compile(r"(?:\b(?:[A-Za-z]\.){2,}|\b(?:Inc|Co|Corp|Ltd|No|vs|St|Jr|Sr|Dr|Mr|Ms|Mrs|approx|incl|Dept)\."
                        r"|\b[A-Z]\.)$")  # U.S., e.g., 8 U.S.C., Inc.
HEADING_WORDS = re.compile(r"qualifications|requirements|required|preferred|nice[- ]to[- ]have|bonus|must[- ]haves?"
                           r"|minimum|basic|ideal|about you|you(?:'ll| will)? (?:have|bring|need)|good fit"
                           r"|look(?:ing)? for|\bplus\b", I)
HEADING_START = re.compile(r"(?:what|who|about|you|your|ideal|ideally|bonus|nice|preferred|required|requirements"
                           r"|minimum|basic|must|qualifications|skills|desired|additional|key|strong|plus)\b", I)

EEO = re.compile(r"regardless of|without regard to|on the basis of|\bdiscriminat|equal (?:employment )?opportunit"
                 r"|protected (?:veteran|class|characteristic|status)|national origin|affirmative action", I)
NOISE = re.compile(r"unauthori[sz]ed|third[- ]part(?:y|ies)|(?:recruit\w*|placement|staffing) agenc|sanction|embargo"
                   r"|\bposters?\b|know your rights|E-?Verify", I)
H1B = re.compile(r"\bH-?1-?B\b", I)
OPT = re.compile(r"(?<![A-Za-z])(?:STEM[ /-]?)?OPT\b|\bF-1\b|(?i:(?:optional|curricular) practical training)")
AUTHORIZED = re.compile(r"\bauthori[sz]ed\s+to\s+(?:work|be\s+employed|accept\s+employment)\b"
                        r"|\b(?:eligible|permitted|entitled|legally able|legally allowed)\s+to\s+(?:work|be\s+employed)"
                        r"\s+(?:in|within)\b|\bwork(?:ing)?\s+authori[sz]ation\b"  # not "eligible to work from" a state
                        r"|\bauthori[sz]ation\s+to\s+(?:work|be\s+employed)\b|\bwork\s+permit\b"
                        r"|\bright\s+to\s+work\s+in\b", I)
CLEARANCE_WORDS = re.compile(r"\b(?:security|government|federal|DoD|DOE|secret|U\.?S\.?)\s+clearances?\b"
                             r"|\bclearances?\s+eligib|\beligib\w*\s+(?:for|to\s+obtain)\s+(?:an?\s+)?(?:U\.?S\.?\s+)?"
                             r"(?:security\s+)?clearance|\bclearances?\b(?:\W+\w+){0,3}?\W+(?:secret|TS|SCI)\b"
                             r"|\bTS/SCI\b|\btop[- ]secret\b|\bpolygraph\b"
                             r"|\bpublic trust\s+(?:clearance|position|background|investigation)", I)
US_PERSON = re.compile(r"(?<!non-)(?<!non )\b(?-i:U\.?\s?S\.?|United States|American)\s+"
                       r"(?:citizens?(?:hip)?|nationals?|persons?)\b|\bcitizenship\s+(?:is\s+)?required\b"
                       r"|\bcitizens?\s+only\b|\bgreen[- ]card\b|\bpermanent\s+residen(?:t|ts|cy|ce)\b", I)
EXPORT_CONTROL = re.compile(r"\bITAR\b|\bexport[- ]controll?(?:ed|s)?\b", I)
SPONSOR = re.compile(r"\bsponsor", I)
VISA_WORDS = re.compile(r"\bvisas?\b|\bH-?1-?B\b|\bimmigration\b|\bemployment[- ]based\b|\bTN\s+(?:status|visa)\b"
                        r"|\bwork\s+authori[sz]ation\b|\bgreen[- ]card\b", I)
NEGATED = re.compile(r"(?:\b(?:not|no|unable|cannot|never|without)\b|n't\b)(?:\W+\w+){0,6}?\W+(?:\w+[- ])?sponsor", I)
NOT_AFTER = re.compile(r"\bsponsor\w*(?:\W+\w+){0,3}?\W+(?:not|unavailable)\b", I)
FUTURE = re.compile(r"\b(?:current|future)\b(?:\W+\w+){0,4}?\W+(?:\w+[- ])?sponsor"
                    r"|\bsponsor\w*(?:\W+\w+){0,6}?\W+(?:now|currently|in the future)\b", I)
REQUIRING = re.compile(r"\b(?:requir(?:e|es|ing)|need(?:s|ing)?)\s+(?:[\w-]+\s+){0,3}?sponsorship\b", I)
OTHER_SPONSORS = re.compile(r"executive sponsor|sponsor banks?|(?:plan|financial|clinical) sponsors?|clinical|\bCROs?\b"
                            r"|sponsored (?:events?|conferences?|products?|placements?|research)|event sponsor"
                            r"|sponsorships? (?:packages?|activations?|deals?|logistics|benefits|opportunit|evaluation"
                            r"|strategy|management|lead|marketing)", I)


def sentences(line: str) -> list[str]:
    """A line of a posting split into sentences, without splitting after "U.S." or "e.g."."""
    parts, start = [], 0
    for end in SENTENCE_END.finditer(line):
        if NOT_AN_END.search(line, start, end.start()):
            continue
        parts.append(line[start:end.start()])
        start = end.end()
    parts.append(line[start:])
    return [" ".join(part.split()) for part in parts if part.strip()]


def as_heading(line: str) -> str | None:
    """The line as a section heading ("Must haves:", "Preferred qualifications"), or None if it isn't one.
    A bullet like "NYC-based applicants preferred" isn't a heading."""
    text = line.strip(" \t-–•*·")
    if not text or text[-1] in ".!?;,)":
        return None
    words = len(text.split())
    if (text.endswith(":") and words <= 8) or (words <= 5 and HEADING_START.match(text)):
        return text.rstrip(": ")
    return None


def about_work_authorization(sentence: str) -> bool:
    if EEO.search(sentence):
        return False
    strong = H1B.search(sentence) or OPT.search(sentence)
    if NOISE.search(sentence) and not strong:
        return False
    if (strong or AUTHORIZED.search(sentence) or CLEARANCE_WORDS.search(sentence) or US_PERSON.search(sentence)
            or EXPORT_CONTROL.search(sentence)):
        return True
    if SPONSOR.search(sentence):
        if VISA_WORDS.search(sentence):
            return True
        return not OTHER_SPONSORS.search(sentence) and bool(
            NEGATED.search(sentence) or NOT_AFTER.search(sentence) or FUTURE.search(sentence)
            or REQUIRING.search(sentence))
    return bool(re.search(r"\bvisas?\b", sentence, I)
                and re.search(r"holder|status|categor|transfer|requir", sentence, I))


def extract(description: str, limit: int = 8) -> str:
    """The posting's sentences about visas and work authorization, one per line, or ''.

    A sentence under a heading such as "Must haves:" or "Preferred qualifications" is marked
    "[under: <heading>]", since that tells a required clearance from a preferred one.
    """
    found, heading, since = [], "", 0
    for line in (description or "").split("\n"):
        parts, k = sentences(line), 0
        while k < len(parts):
            sentence = parts[k]
            if len(found) < limit and about_work_authorization(sentence):
                if len(sentence) < 60 and k + 1 < len(parts):  # "Are a US person. We have agreements with the
                    k += 1                                      # US Government that mandate this for these roles."
                    sentence = f"{sentence} {parts[k]}"
                entry = sentence[:600]
                if heading and since <= 15:
                    entry = f"[under: {heading}] {entry}"
                if entry not in found:
                    found.append(entry)
            k += 1
        title = as_heading(line)
        if title is not None:  # a heading the rules can't use still ends the previous one's section
            heading, since = (title if HEADING_WORDS.search(title) else ""), 0
        else:
            since += 1
    return "\n".join(found)


def parse(snippet: str) -> list[tuple[str, str]]:
    """extract()'s lines as (heading, sentence) pairs."""
    pairs = []
    for line in (snippet or "").split("\n"):
        match = re.match(r"\[under: (.*?)\] (.*)$", line)
        pairs.append((match.group(1), match.group(2)) if match else ("", line))
    return [(heading, sentence) for heading, sentence in pairs if sentence.strip()]


# ---------------------------------------------------------------- 2a. the verdict by rules (the fallback)

PREFERRED = re.compile(r"prefer|a plus|nice[- ]to[- ]have|\bbonus\b|advantage|differentiat|desir|\bideal", I)
CONDITIONAL = re.compile(r"\b(?:some|certain|specific)\s+(?:\w+\s+)?(?:roles|portfolios|positions|programs|projects"
                         r"|engagements|customers|teams)|only some|for (?:public sector|government|federal|defense)"
                         r" (?:roles|positions|work)|\bmay\s+(?:also\s+)?(?:be\s+)?requir|depending on"
                         r"|(?:if|where|when) required", I)
CAVEAT = re.compile(r"every (?:role|candidate|position)|all (?:roles|candidates|positions)|in all cases", I)
REQUIREMENT = re.compile(r"\bmust\b|\brequir|\bmandat|\bonly\b|\bneed to be\b|\bconform|\beligib|\bhave to be\b", I)
STATED_REQUIREMENT = re.compile(r"\bmust\b|\brequire[sd]?\b|\bmandat", I)  # beats a "Nice to have" heading
HOLDS_CLEARANCE = re.compile(r"clearance|\b(?:active|current|maintain|hold|obtain)", I)  # not "environments up to Top Secret"
OPT_WELCOME = re.compile(r"(?i:consider|welcome|accept|open to|eligib|hire|may apply|can apply|encourag)\w*\b[^.;]{0,80}?"
                         r"(?:(?<![A-Za-z])(?:STEM[ /-]?)?OPT\b|(?i:practical training))"
                         r"|(?<![A-Za-z])(?:STEM[ /-]?)?OPT\b[^.;]{0,60}?(?i:welcome|eligible|consider|accept|encourag)")
SAYS_YES = re.compile(r"\b(?:we|company|employer|firm|team)\s+(?:\w+\s+){0,2}?sponsors?\s+(?:\w+\s+){0,2}?"
                      r"(?:visas?|H-?1-?B|immigration|work)|\b(?:visa|H-?1-?B|immigration|employment)\s+sponsorship\s+"
                      r"(?:is\s+|may\s+be\s+|will\s+be\s+|can\s+be\s+)?(?:available|offered|provided|possible|supported)"
                      r"|\b(?:will|can|able to|happy to|willing to|open to)\s+(?:\w+\s+)?sponsor", I)
MAY_NOT = re.compile(r"\bmay not be able to\b|\bdoes not anticipate\b|\bnot be considered\b|\bineligible\b", I)
WITHOUT_RESTRICTION = re.compile(r"without (?:any )?restrictions?|unrestricted (?:work|employment|authori)", I)


def says_no(clause: str) -> bool:
    if CAVEAT.search(clause):  # "we aren't able to sponsor visas for every role": a yes with a caveat
        return False
    return bool(NEGATED.search(clause) or NOT_AFTER.search(clause)
                or (SPONSOR.search(clause) and MAY_NOT.search(clause))
                or (REQUIRING.search(clause) and re.search(r"\bnot\b|n't\b|\bineligible\b|\bunable\b", clause, I)))


def clause_verdict(clause: str, hedged: bool) -> str:
    if CLEARANCE_WORDS.search(clause) and (HOLDS_CLEARANCE.search(clause) or REQUIREMENT.search(clause)):
        return UNCLEAR if hedged else CLEARANCE
    if US_PERSON.search(clause) and (REQUIREMENT.search(clause) or len(clause) < 60):
        return UNCLEAR if hedged else CITIZENS
    if says_no(clause):
        return OPT_ONLY if OPT_WELCOME.search(clause) else NO
    if OPT_WELCOME.search(clause):
        return OPT_ONLY
    if SAYS_YES.search(clause) or (CAVEAT.search(clause) and SPONSOR.search(clause)):
        return SPONSORS
    if AUTHORIZED.search(clause):
        return NO if WITHOUT_RESTRICTION.search(clause) else UNCLEAR
    if VISA_WORDS.search(clause) or OPT.search(clause) or US_PERSON.search(clause):
        return UNCLEAR
    return NOT_STATED  # e.g. "the employer may need an export license for some applicants": not about sponsorship


def sentence_verdict(sentence: str, heading: str = "") -> str:
    """The rules' verdict on one sentence. A hedge in parentheses ("relevant for only some roles") covers the
    whole clause, but "(TS/SCI eligibility preferred)" doesn't make the clearance before it optional."""
    under_preferred = bool(heading and PREFERRED.search(heading))
    verdicts = []
    for clause in filter(str.strip, re.split(r";\s*", sentence)):
        main = re.sub(r"\([^)]*\)", " ", clause)
        hedged = ((under_preferred and not STATED_REQUIREMENT.search(clause))
                  or bool(CONDITIONAL.search(clause) or PREFERRED.search(main)))
        verdicts.append(clause_verdict(main, hedged))
        for aside in re.findall(r"\(([^)]*)\)", clause):  # "[Preferred] Active clearance (i.e. TS/SCI)": still preferred
            verdicts.append(clause_verdict(aside, hedged or bool(PREFERRED.search(aside) or CONDITIONAL.search(aside))))
    return min(verdicts, key=VERDICTS.index, default=NOT_STATED)


def rules_verdict(snippet: str) -> tuple[str, str]:
    """The rules' verdict on a posting's extract(), and the sentence it rests on."""
    best, quote = NOT_STATED, ""
    for heading, sentence in parse(snippet):
        verdict = sentence_verdict(sentence, heading)
        if VERDICTS.index(verdict) < VERDICTS.index(best):
            best, quote = verdict, sentence
    return best, quote


# ---------------------------------------------------------------- 2b. the verdict by AI

PROMPT = """You check what a US job posting says about visa sponsorship, for MBA students on F-1 visas: after graduating they work on OPT or STEM OPT, then need an employer to sponsor an H-1B.

You get the posting's sentences about visas and work authorization. A sentence may start with the heading it appears under, like [under: Preferred qualifications]. Pick the first verdict that applies:

1. clearance: the role requires an active U.S. security clearance (Secret, Top Secret, TS/SCI) or eligibility to obtain one. Eligibility listed as a qualification is a requirement even when already holding a clearance is only "an advantage" or "preferred": "Eligibility for security clearance; existing clearance is an advantage" is clearance.
2. citizens_only: the role requires U.S. citizenship, permanent residency (a green card) or "U.S. person" status, e.g. under ITAR or other export-control rules.
3. opt_only: it says it won't sponsor visas, or won't sponsor an H-1B, but candidates on OPT or STEM OPT may apply.
4. no_sponsorship: it won't or may not sponsor a work visa for this role, e.g. "does not provide visa sponsorship", "not eligible for visa sponsorship, including H-1B transfers", "may not be able to support future H-1B sponsorship", "does not anticipate providing sponsorship"; or applicants must be authorized to work "without current or future sponsorship" or "without restriction". Listing OPT among the statuses it won't sponsor is still no_sponsorship.
5. sponsors: it says it sponsors, or will try to sponsor, work visas, e.g. "We do sponsor visas!" or "visa sponsorship is available", even if it adds that not every role or candidate can be sponsored.
6. unclear: it asks for work authorization (e.g. "must be legally authorized to work in the U.S.") without saying whether it sponsors; or a clearance or citizenship requirement is only preferred, "a plus", listed under a preferred or nice-to-have heading, or applies only to some roles, portfolios or engagements (e.g. "may be required for certain engagements").
7. not_stated: nothing about this role's visas or work authorization.

Verdicts 1 and 2 need a requirement for this role, not a preference:
- A line under a heading like "Must haves", "Minimum qualifications", "What we look for" or "You may be a good fit if you" states a requirement. A line under "Preferred", "Nice to have" or "Bonus" states a preference, unless the line itself says "must" or "requires".
- A parenthetical about something else doesn't soften the line: "An active TS/SCI clearance (Full Scope Polygraph is a nice to have)" requires the clearance.
- "Are a US person. We have agreements with the US Government that mandate this for these roles." requires U.S.-person status for this role, even if the posting also says only some of its teams need a clearance.

Ignore equal-opportunity statements that list citizenship, E-Verify notices, export rules about sanctioned countries, notes that the employer may need an export license to hire some foreign nationals, notes to recruiting agencies, and other meanings of "sponsor" (sponsored events, executive sponsors, clinical-trial sponsors, company-sponsored benefits).

quote: the sentence or clause that decided the verdict, copied word for word, without the [under: ...] heading. Leave it empty for not_stated."""


class PostingVerdict(BaseModel):
    verdict: Literal["clearance", "citizens_only", "opt_only", "no_sponsorship", "sponsors", "unclear", "not_stated"]
    quote: str = Field(description="The sentence or clause that decided the verdict, word for word; empty for not_stated")


AI_VERDICTS: dict[str, tuple[str, str]] = {}  # extract() text -> (verdict, quote): boilerplate is read once
last_run: dict = {}  # how the last check went, for the command line report


def find_quote(quote: str, snippet: str) -> str:
    """The AI's quote as it appears in the posting, or the posting sentence it paraphrased, or ''."""
    candidates = [sentence for _, sentence in parse(snippet)]
    quote = " ".join(re.sub(r"^\s*\[under: [^\]]*\]\s*", "", quote or "").split()).strip(" \"'“”")
    if not quote or not candidates:
        return ""
    for sentence in candidates:
        at = sentence.lower().find(quote.lower())
        if at >= 0:
            return sentence[at:at + len(quote)]
    from rapidfuzz import fuzz, process
    match = process.extractOne(quote, candidates, scorer=fuzz.partial_ratio)
    return match[0] if match and match[1] >= 80 else ""


def ai_verdicts(snippets: Iterable[str]) -> dict[str, tuple[str, str]]:
    """The AI's (verdict, quote) for each distinct snippet it could read. Snippets already in AI_VERDICTS (which
    the app keeps from one refresh to the next) aren't sent again."""
    wanted = {snippet for snippet in snippets if snippet}
    todo, error = sorted(wanted - AI_VERDICTS.keys()), ""
    if todo and os.getenv("OPENAI_API_KEY"):
        from langchain_core.messages import HumanMessage, SystemMessage
        try:
            model = make_llm(fast=True, temperature=0).with_structured_output(PostingVerdict)
            replies = model.batch([[SystemMessage(PROMPT), HumanMessage(snippet)] for snippet in todo],
                                  config={"max_concurrency": 8}, return_exceptions=True)
        except Exception as err:  # the rules still give every posting a verdict
            replies, error = [], type(err).__name__
        if len(AI_VERDICTS) > 5000:
            AI_VERDICTS.clear()
        for snippet, reply in zip(todo, replies):
            if isinstance(reply, PostingVerdict):
                quote = find_quote(reply.quote, snippet) if reply.verdict != NOT_STATED else ""
                AI_VERDICTS[snippet] = (reply.verdict, quote)
            elif isinstance(reply, Exception):
                error = error or type(reply).__name__
    elif todo:
        error = "no OpenAI API key"
    last_run.update(postings_with_wording=len(wanted), read_by_ai=len(wanted & AI_VERDICTS.keys()), error=error)
    return {snippet: AI_VERDICTS[snippet] for snippet in wanted if snippet in AI_VERDICTS}


def check(frame: pd.DataFrame) -> pd.DataFrame:
    """Replace the rules' verdicts (from jobs.prepare) with the AI's wherever the AI read the posting."""
    found = ai_verdicts(frame["visa_text"])
    if not found:
        return frame
    verdicts, quotes = [], []
    for text, rule_verdict, rule_quote in zip(frame["visa_text"], frame["visa_posting"], frame["visa_quote"]):
        verdict, quote = found.get(text, (rule_verdict, rule_quote))
        if verdict != NOT_STATED and not quote and verdict == rule_verdict:
            quote = rule_quote  # the AI's quote wasn't in the posting, but the rules found the same answer
        verdicts.append(verdict)
        quotes.append(quote)
    frame = frame.copy()
    frame["visa_posting"], frame["visa_quote"] = verdicts, quotes
    return frame
