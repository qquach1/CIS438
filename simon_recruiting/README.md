# 🎓 Simon Career Hub

An MBA recruiting platform for Simon Business School students, built for CIS438. It puts the week's best MBA
jobs, H-1B sponsorship data and visa news, and an application tracker that updates itself from your inbox in
one Streamlit app, with LangGraph agents doing the reading and routing.

> A student project. Not affiliated with the University of Rochester or Simon Business School. Visa information
> is general, not legal advice.

## What's in it

| Page | What it does | The AI part |
|---|---|---|
| **Jobs of the Week** | MBA-track roles from 77 employers' job boards, ranked by an MBA-fit score (asks for an MBA, MBA internship, core function, level, recency), with each employer's H-1B record, filters, charts and Apply / Save buttons. | A weekly brief written from the feed's numbers (`gpt-4.1-mini`). |
| **International Hub** | What's changing for F-1 students (Federal Register rules with comment deadlines, Google News), an H-1B lookup for any employer, top sponsors by industry and state, national trends, MBA roles at proven sponsors, and CPT / OPT / STEM OPT / H-1B basics with official links. | A cited brief on recent rule changes (`gpt-4.1`). Code checks each rule's comment deadline and whether it names students, so the model can't call a closed comment period open or stretch a rule to cover OPT. |
| **Application Tracker** | A Kanban board (Saved → Applied → Assessment → Interview → Offer / Rejected) that fills itself from email. Use the demo inbox ("Jordan", a made-up student) or connect a real inbox over IMAP. | A **LangGraph router** reads every email (below). |
| **Career Copilot** | A chat over all of the above: *"Which product roles this week are at H-1B sponsors?"*, *"Does DoorDash sponsor, and where does my application stand?"*, *"Draft a follow-up for my oldest application."* | Three tool-using agents (jobs, visas, tracker), coordinated by a **LangGraph supervisor** or a **router**. You can switch between them in the app. |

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
| Public job-board APIs of the 77 employers in `companies.py`: 61 on Greenhouse, 11 on Ashby, 4 on Lever, and amazon.jobs' search | Jobs of the Week | Refreshed in the background every 6 hours. A saved snapshot (`data/jobs_snapshot.json.gz`) shows instantly meanwhile. |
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
| `OPENAI_FAST_MODEL` | `gpt-4.1-mini` | The email router and the jobs brief |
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
| `st_recruiting.py` | Entry point: theme, sidebar and top navigation |
| `page_jobs.py`, `page_international.py`, `page_tracker.py`, `page_copilot.py` | The four pages |
| `email_agent.py` | The LangGraph email router |
| `copilot.py` | The Copilot's agents, tools, supervisor and router |
| `insights.py` | The two AI briefs |
| `jobs.py`, `companies.py`, `feed.py` | Job-board fetchers, the MBA filter and fit score, the employer list, background refresh |
| `h1b.py`, `build_h1b_data.py` | USCIS H-1B data: build, lookup and rankings |
| `news.py` | Federal Register and Google News |
| `inbox.py`, `tracker.py` | Demo inbox, IMAP and `.eml` parsing; the SQLite tracker |
| `app_data.py`, `config.py`, `ui.py`, `nav.py` | Caching, settings, styling helpers, page registry |

## Limits

- H-1B counts are approvals, not job offers, and past sponsorship doesn't guarantee a role will be sponsored.
  Some roles, such as defense work that needs a clearance, are limited to US persons.
- The job feed covers the 77 employers in `companies.py`, not every company that hires MBAs.
- The JSearch path was tested without a live key. The IMAP path was tested against a local test server that
  behaves like Gmail, not a live account. The demo inbox is fictional.
- On Community Cloud the tracker database lives on the app's temporary disk and resets when the app restarts.
