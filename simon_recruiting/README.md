# 🎓 Simon Career Hub

An MBA recruiting platform for Simon Business School students, built for CIS438. It puts the week's best MBA
jobs, H-1B sponsorship data and visa news, and an application tracker that updates itself from your inbox in
one Streamlit app, with LangGraph agents doing the reading and routing.

> A student project. Not affiliated with the University of Rochester or Simon Business School. Visa information
> is general, not legal advice.

## What's in it

The app opens on a title page that sums up the hub in one sentence and links to each of its four pages:

| Page | What it does | The AI part |
|---|---|---|
| **Jobs of the Week** | MBA-track roles from 77 employers' job boards, ranked by an MBA-fit score (asks for an MBA, MBA internship, core function, level, recency), with a sponsorship check on every posting, filters for visa holders, charts and Apply / Save buttons. | The **sponsorship check** reads what each posting says about visas (below), and a weekly brief is written from the feed's numbers (`gpt-4.1-mini`). |
| **International Hub** | What's changing for F-1 students (Federal Register rules with comment deadlines, Google News), an H-1B lookup for any employer, top sponsors by industry and state, national trends, MBA roles likely to sponsor (and the postings that rule it out, in their own words), and CPT / OPT / STEM OPT / H-1B basics with official links. | A cited brief on recent rule changes (`gpt-4.1`). Code checks each rule's comment deadline and whether it names students, so the model can't call a closed comment period open or stretch a rule to cover OPT. |
| **Application Tracker** | A Kanban board (Saved → Applied → Assessment → Interview → Offer / Rejected) that fills itself from email. Use the demo inbox ("Jordan", a made-up student) or connect a real inbox over IMAP. | A **LangGraph router** reads every email (below). |
| **Career Copilot** | A chat over all of the above: *"Which product roles this week are likely to sponsor an H-1B?"*, *"Does DoorDash sponsor, and where does my application stand?"*, *"Draft a follow-up for my oldest application."* | Three tool-using agents (jobs, visas, tracker), coordinated by a **LangGraph supervisor** or a **router**. You can switch between them in the app. |

## How the AI works

### Email router (Application Tracker)

```mermaid
flowchart LR
    A[New email] --> B[Keyword pre-filter]
    B -->|not job mail| I[Ignore]
    B --> C{Router LLM<br/>structured output}
    C -->|application received| D[New-application extractor]
    C -->|assessment, interview,<br/>offer, rejection| E[Status-update extractor]
    C -->|alerts, outreach, not job| I
    D --> T[(Tracker, SQLite)]
    E --> T
```

- `email_agent.py` is a `StateGraph`. The router node classifies each email into one of 7 categories with
  structured output and returns `Command(goto=...)` to send it to a specialist node.
- Emails are triaged in parallel with `graph.batch(..., max_concurrency=6)`, then applied oldest first.
- Plain code, not the LLM, writes to the database (`tracker.apply_decision`). It matches the email to an
  application by company and the closest role title (rapidfuzz), and never moves an application backwards.
- Every decision is logged under **AI activity**. Use **Timeline** to fix a stage by hand.

### Sponsorship check (Jobs of the Week, International Hub, Copilot)

An employer's H-1B record and a posting's own words can disagree. Affirm had 119 H-1B approvals in FY2022, but
its MBA postings say "visa sponsorship is not available for this position". Anthropic had 5, and its postings
say "We do sponsor visas!". So the app reads each posting (`sponsorship.py`):

1. **Find the sentences.** Rules pick out what a posting says about visas, work authorization, U.S. citizenship
   or U.S.-person status, and security clearances. This runs on the full posting, before the feed keeps only the
   first 1,500 characters, because these sentences are usually near the end. It skips equal-opportunity
   boilerplate, E-Verify notices, sanctioned-country export rules and the other meanings of "sponsor" (events,
   executive sponsors, clinical trials). SpaceX and Anduril list thousands of jobs without descriptions, so
   their MBA-track postings are fetched one by one.
2. **Read them.** The fast model returns a verdict with structured output: sponsors, OPT only, no sponsorship,
   U.S. persons only, clearance required, unclear or not stated. It also returns the sentence it relied on,
   which code checks against the posting. Wording that many postings share is read once. Without an API key,
   the rules give the verdict.
3. **Combine.** A posting's own "no" overrides the employer's record. A posting that says nothing is rated by
   the employer's FY2022 H-1B approvals: 10+ likely, 1–9 possible. If at least a quarter of that employer's
   postings in the feed rule sponsorship out, the card says so ("10 of the 20 Affirm postings in the feed rule
   out sponsorship") but keeps the rating, because employers often mark only some roles, such as entry-level
   consulting or government work.

Job cards and tables show the sentence each verdict rests on. In the **Sponsorship** filter, **Open to visa
holders** hides postings that rule sponsorship out, and **Likely to sponsor** keeps postings that say they sponsor,
plus silent ones at employers with 10+ approvals. The Copilot's `search_jobs` tool has the same two filters, and
the weekly brief counts both groups.

### Career Copilot

- **Supervisor mode** (`langgraph_supervisor.create_supervisor`): one LLM hands the question to one or more agents
  in turn and writes a single answer from their results.
- **Router mode** (a `StateGraph` with a structured-output router node): each question goes to exactly one
  agent, which is faster and cheaper.
- Each agent is a LangChain `create_agent` with its own prompt and tools:
  - jobs agent: `search_jobs`, `job_market_summary`
  - visa agent: `h1b_sponsor_history`, `top_h1b_sponsors`, `visa_updates`
  - tracker agent: `my_applications`, `application_timeline`, `follow_up_candidates`
- An `InMemorySaver` checkpointer keeps the conversation, so follow-ups like *"do they sponsor?"* work.
- Turn on **Show agent steps** to watch the routing and tool calls.

## Data sources

| Source | Used for | Freshness |
|---|---|---|
| Public job-board APIs of the 77 employers in `companies.py`: 61 on Greenhouse, 11 on Ashby, 4 on Lever, and amazon.jobs' search | Jobs of the Week | Refreshed every 6 hours by a separate background process, so pages stay quick while it runs. A saved snapshot (`data/jobs_snapshot.json.gz`) shows instantly meanwhile. |
| [USCIS H-1B Employer Data Hub](https://www.uscis.gov/tools/reports-and-studies/h-1b-employer-data-hub), FY2019–FY2022 | H-1B lookup, rankings, sponsor badges | Built once into `data/h1b_employers.csv.gz` (118,140 employers). FY2022 is the latest complete year USCIS publishes. |
| [Federal Register API](https://www.federalregister.gov/developers/documentation/api/v1) | Official rules and notices on OPT, CPT, F-1 and H-1B | Cached for 6 hours |
| Google News RSS | Visa headlines | Cached for 1 hour |
| JSearch on RapidAPI (optional) | LinkedIn and Indeed listings through Google for Jobs | Only with `JSEARCH_API_KEY` |

LinkedIn and Indeed have no public job APIs and forbid scraping, so the app uses employers' own job boards, which
are the source those sites list from. myvisajobs.com builds on the same USCIS records the app uses directly.

## Run it locally

You need Python 3.10 or newer and an OpenAI API key.

```bash
cd simon_recruiting
pip install -r requirements.txt
streamlit run st_recruiting.py
```

The app looks for `OPENAI_API_KEY` in a `.env` file in this folder or any folder above it, for example:

```
OPENAI_API_KEY=sk-...
```

Optional settings, also read from `.env` or Streamlit secrets:

| Setting | Default | What it changes |
|---|---|---|
| `OPENAI_MODEL` | `gpt-4.1` | The Copilot and the visa brief |
| `OPENAI_FAST_MODEL` | `gpt-4.1-mini` | The email router, the jobs brief and the sponsorship check |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | An OpenAI-compatible endpoint |
| `JSEARCH_API_KEY` | none | Adds LinkedIn and Indeed listings through JSearch |

## Deploy it (Streamlit Community Cloud)

1. Push this repository to GitHub.
2. At [share.streamlit.io](https://share.streamlit.io), choose **Create app** and pick the repository and branch.
3. Set **Main file path** to `simon_recruiting/st_recruiting.py`.
4. Under **Advanced settings**, choose Python 3.12 and paste your secrets:

   ```toml
   OPENAI_API_KEY = "sk-..."
   # JSEARCH_API_KEY = "..."   # optional
   ```

5. Deploy. Community Cloud installs `simon_recruiting/requirements.txt`, and the theme in
   `simon_recruiting/.streamlit/config.toml` applies automatically.

Before a demo, open the app a few minutes early. Community Cloud puts idle apps to sleep, and the first visit
loads the data and writes the AI briefs, which takes about 30 seconds. Later visits are fast because those
results are cached.

## Connecting a real inbox

On **Application Tracker → My inbox**, enter an email address and an **app password**. Gmail, Yahoo and iCloud
need one: turn on 2-Step Verification, then create an app password in your account's security settings. A Gmail
app password works with or without its spaces.

Microsoft accounts can't connect this way. Outlook.com and Hotmail stopped accepting passwords from other apps in
September 2024, and school Microsoft 365 accounts such as Simon's already had. Forward your job emails to a Gmail
account instead, or add them by hand (below).

- For Gmail, the app runs Gmail's own search, so only likely job emails are downloaded. Promotions and LinkedIn
  job alerts are left out.
- The app only reads mail. It opens the inbox read-only (`EXAMINE`) and reads with `BODY.PEEK`, so messages stay
  unread. It never sends, moves or deletes anything.
- It checks the mail server's certificate before sending the password. The password is kept in the app's memory
  for your session only and is never written to disk.
- While the page is open, it checks for new mail every 2 minutes and downloads only emails it hasn't read yet.

You can also paste an email or upload an `.eml` file under **Add an email**.

## Rebuilding the data

```bash
python build_h1b_data.py           # download the USCIS files (cached in .uscis_cache/) and rebuild the H-1B table
python jobs.py --snapshot          # fetch every job board now and save a fresh snapshot
```

## Files

| File | What's in it |
|---|---|
| `st_recruiting.py` | Entry point: theme, navigation, and the sidebar's inbox, data-sources and creator cards. It loads the four pages and the H-1B table in a background thread while the title page shows |
| `page_welcome.py` | The title page: the hub in one sentence, two buttons in, and a card for each page |
| `page_jobs.py`, `page_international.py`, `page_tracker.py`, `page_copilot.py` | The four pages |
| `email_agent.py` | The LangGraph email router |
| `copilot.py` | The Copilot's agents, tools, supervisor and router |
| `insights.py` | The two AI briefs |
| `jobs.py`, `companies.py`, `feed.py` | Job-board fetchers, the MBA filter and fit score, the employer list, and the refresh, which runs in a Python process of its own so it never holds up the server |
| `sponsorship.py` | The sponsorship check: finds a posting's visa wording, reads it with the AI (or rules), combines it with H-1B data |
| `h1b.py`, `build_h1b_data.py` | USCIS H-1B data: build, lookup and rankings |
| `news.py` | Federal Register and Google News |
| `inbox.py`, `tracker.py` | Demo inbox, IMAP and `.eml` parsing; the SQLite tracker |
| `app_data.py`, `config.py`, `ui.py`, `nav.py` | Caching, settings, the dashboard components (page header, stat tiles, cards, Kanban lanes) and their CSS, page registry |
| `.streamlit/config.toml`, `assets/` | The theme (light and dark follow the viewer's system setting; switch in ⋮ → Settings), fonts, the seal and the creator photo. The type follows Rochester's brand: Inter for text, and Source Serif 4 for page titles, standing in for the brand's Ivy Presto, which isn't free; code is in JetBrains Mono. The dashboard layout takes its cues from Lovable's Hybrid Desk Booking template, in Rochester colors. Fill in `CREATOR` in `ui.py` for the sidebar card |

## Limits

- H-1B counts are approvals, not job offers, and past sponsorship doesn't guarantee a role will be sponsored.
  Most postings say nothing about visas, and for those the app has only the employer's record to go on.
- The sponsorship check can misread a posting, so the sentence it relied on is always shown. Check it, and ask
  the recruiter, before ruling a job in or out.
- The job feed covers the 77 employers in `companies.py`, not every company that hires MBAs.
- The JSearch path was tested without a live key. The IMAP path was tested against a local test server that
  behaves like Gmail, not a live account. The demo inbox is fictional.
- On Community Cloud the tracker database lives on the app's temporary disk and resets when the app restarts.
