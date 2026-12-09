# 🎓 Simon Career Hub

An MBA recruiting platform for Simon Business School students, built for CIS438. It puts the week's best MBA
jobs, H-1B sponsorship data and visa news, an application tracker that updates itself from your inbox, and a
networking tracker for coffee chats in one Streamlit app, with LangGraph agents doing the reading and routing.

> A student project. Not affiliated with the University of Rochester or Simon Business School. Visa information
> is general, not legal advice.

## What's in it

The app opens on a title page that sums up the hub in one sentence and links to each of its five pages:

| Page | What it does | The AI part |
|---|---|---|
| **Jobs of the Week** | MBA-track roles from 77 employers' job boards, ranked by an MBA-fit score (asks for an MBA, MBA internship, core function, level, recency), with a sponsorship check on every posting, filters for visa holders, charts and Apply / Save buttons. | The **sponsorship check** reads what each posting says about visas (below), and a weekly brief is written from the feed's numbers (`gpt-4.1-mini`). |
| **International Hub** | What's changing for F-1 students (Federal Register rules with comment deadlines, Google News), an H-1B lookup for any employer, top sponsors by industry and state, national trends, MBA roles likely to sponsor (and the postings that rule it out, in their own words), and CPT / OPT / STEM OPT / H-1B basics with official links. | A cited brief on recent rule changes (`gpt-4.1`). Code checks each rule's comment deadline and whether it names students, so the model can't call a closed comment period open or stretch a rule to cover OPT. |
| **Application Tracker** | A Kanban board (Saved → Applied → Assessment → Interview → Offer / Rejected) that fills itself from email. Use the demo inbox ("Jordan", a made-up student) or connect a real inbox over IMAP. When an interview invitation arrives, its card gets an **interview prep pack**: the company's recent news, what the role asks for, likely questions, talking points for *"Why this company?"* and, for international students, how to answer *"Will you need sponsorship?"* with the employer's H-1B record. | A **LangGraph router** reads every email (below), and writes the prep pack for each interview invitation. |
| **Networking** | Your LinkedIn connections (imported from LinkedIn's own export) and the people your inbox brings in, matched to companies, so job cards and tracker cards say *"You know 2 people at Stripe"*. A coffee-chat board (To reach out → Reached out → In touch → Chatted → Referred) shows when a follow-up or a thank-you note is due. | The email router's **networking route** adds a recruiter, an alum's reply or a referral to the board, or moves them along. The Copilot's networking agent drafts outreach and thank-you notes. |
| **Career Copilot** | A chat over all of the above: *"Which product roles this week are likely to sponsor an H-1B?"*, *"Does DoorDash sponsor, and where does my application stand?"*, *"Who do I know at companies hiring for strategy & operations?"*, *"Draft a thank-you note for my last coffee chat."* | Four tool-using agents (jobs, visas, tracker, networking), coordinated by a **LangGraph supervisor** or a **router**. You can switch between them in the app. |

## How the AI works

### Email router (Application Tracker)

```mermaid
flowchart LR
    A[New email] --> B[Keyword pre-filter]
    B -->|not job mail| I[Ignore]
    B --> C{Router LLM<br/>structured output}
    C -->|application received| D[New-application extractor]
    C -->|assessment, interview,<br/>offer, rejection| E[Status-update extractor]
    C -->|networking: outreach,<br/>replies, referrals| N[Contact extractor]
    C -->|alerts, not job| I
    D --> T[(Tracker, SQLite)]
    E --> T
    E -->|interview| P[Interview prep writer<br/>news, posting, H-1B record]
    P --> T
    N --> T
```

- `email_agent.py` is a `StateGraph`. The router node classifies each email into one of 8 categories with
  structured output and returns `Command(goto=...)` to send it to a specialist node.
- Emails are triaged in parallel with `graph.batch(..., max_concurrency=6)`, then applied oldest first.
- Every visitor's demo inbox holds the same emails, so the router reads each of them once per server and day
  and every visitor gets its decisions, prep packs included (`app_data.read_emails`). Emails from a connected
  inbox, or pasted in, are read for their visitor alone.
- Plain code, not the LLM, writes to the database (`tracker.apply_decision`). It matches the email to an
  application by company and the closest role title (rapidfuzz), and never moves an application backwards.
- Networking mail (a recruiter reaching out, an alum's reply, an introduction, a referral) goes to the contact
  extractor, which pulls out the person, their company and title, and what they asked for. Code adds them to
  the network or moves them along the coffee-chat board, and a referral also adds *Referred by …* to the
  matching application. Recruiters who sign an application email join the network too.
- An interview invitation goes on from the status-update extractor to the **interview prep writer**
  (`interview_prep.py`). It gathers the company's headlines from the last 30 days (Google News), its posting in
  the job feed (or a similar one, labeled as such) and its USCIS H-1B record. Two LLM calls then run at once, each
  writing half the pack: the company half (the news worth knowing, *Why this company?*, what to say when asked
  about sponsorship, and what the employer's H-1B record means for that answer) and the role half (what the role
  asks for, likely questions with tips). The model cites headlines by number and code adds the links, so every
  link is a real headline. The pack shows under **Interview prep**, and a later round's invitation replaces it.
  Turning off **International student** hides the sponsorship part.
- Every decision is logged under **AI activity**. Use **Timeline** to fix a stage by hand.

### Networking tracker (Networking, Jobs of the Week, Application Tracker)

LinkedIn doesn't let other apps read a member's connections. Its
[Connections API](https://learn.microsoft.com/en-us/linkedin/shared/integrations/people/connections-api) is
open only to approved partners, and its
[member data portability API](https://learn.microsoft.com/en-us/linkedin/dma/member-data-portability/member-data-portability-member)
only to members in the EU, EEA and Switzerland. Every member can
[download a copy of their data](https://www.linkedin.com/help/linkedin/answer/50191), so the app imports that
(`network.py`):

1. **Import.** Upload the ZIP LinkedIn emails you, or the `Connections.csv` inside it. Only that file is read,
   email addresses in it aren't kept, and profile links are kept only if they point to `linkedin.com/in/`.
   Importing again adds new connections and updates the rest, who keep their history.
2. **Match to companies.** Names are normalized the same way as the H-1B data (no punctuation or legal
   suffixes), with a few aliases such as AWS → Amazon. One name counts as another only if it is the same, or
   the other plus more words, so *Amazon Web Services* counts as Amazon but *Metabase* doesn't count as Meta.
   Job cards, tracker cards and the jobs table show who you know at each company, and the **I know someone**
   filter keeps only those roles.
3. **Keep it current.** The email router's networking route adds the people who write to you and moves them
   along the board; you can also log a message, a chat or a thank-you by hand. Code, not the AI, moves people,
   never backwards, and works out what's next: a follow-up after 7 days without a reply, a thank-you note after
   a chat or a referral.

The demo starts with Jordan's sample network (`data/demo_network.json`, 36 made-up people). Two demo emails
move people along: a reply that sets up a coffee chat, and (under **Simulate new mail**) a referral.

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
  - networking agent: `people_i_know`, `networking_to_do`, `contact_history`. It drafts outreach, follow-ups,
    replies and thank-you notes from what's on record; you send them yourself.
- An `InMemorySaver` checkpointer keeps the conversation, so follow-ups like *"do they sponsor?"* work.
- Turn on **Show agent steps** to watch the routing and tool calls.

## Data sources

| Source | Used for | Freshness |
|---|---|---|
| Public job-board APIs of the 77 employers in `companies.py`: 61 on Greenhouse, 11 on Ashby, 4 on Lever, and amazon.jobs' search | Jobs of the Week | Refreshed every 6 hours by a separate background process, so pages stay quick while it runs. A saved snapshot (`data/jobs_snapshot.json.gz`) shows instantly meanwhile. |
| [USCIS H-1B Employer Data Hub](https://www.uscis.gov/tools/reports-and-studies/h-1b-employer-data-hub), FY2019–FY2022 | H-1B lookup, rankings, sponsor badges | Built once into `data/h1b_employers.csv.gz` (118,140 employers). FY2022 is the latest complete year USCIS publishes. |
| [Federal Register API](https://www.federalregister.gov/developers/documentation/api/v1) | Official rules and notices on OPT, CPT, F-1 and H-1B | Cached for 6 hours, then refreshed in the background |
| Google News RSS | Visa headlines, and company news for interview prep packs | Visa headlines: cached for 1 hour, then refreshed in the background. A company's news: fetched for its prep pack, and reused for 6 hours |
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

The app doesn't reload code you change while it runs (`.streamlit/config.toml` says why), so restart it after
an edit, or start it with `streamlit run st_recruiting.py --server.fileWatcherType auto` while you work on it.

The app looks for `OPENAI_API_KEY` in a `.env` file in this folder or any folder above it, for example:

```
OPENAI_API_KEY=sk-...
```

Optional settings, also read from `.env` or Streamlit secrets:

| Setting | Default | What it changes |
|---|---|---|
| `OPENAI_MODEL` | `gpt-4.1` | The Copilot and the visa brief |
| `OPENAI_FAST_MODEL` | `gpt-4.1-mini` | The email router and its interview prep packs, the jobs brief and the sponsorship check |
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
6. After you push a change, reboot the app (**⋮ → Reboot app** on share.streamlit.io) to load it. The app
   doesn't watch its own code, which would slow every visitor's first page.

Before a demo, open the app a few minutes early. Community Cloud puts idle apps to sleep. When it wakes, the
server loads the pages and the H-1B data, fetches the news, writes both AI briefs and reads the demo inbox in
the background while the first visitor reads the title page, which takes about 30 seconds. A page opened
sooner waits only for what it needs. After that, pages open in about a second. When the news or an AI brief
goes out of date, visitors see the last one while a new one is fetched or written in the background.

## Connecting a real inbox

On **Application Tracker → My inbox**, enter an email address and an **app password**. Gmail, Yahoo and iCloud
need one: turn on 2-Step Verification, then create an app password in your account's security settings. A Gmail
app password works with or without its spaces.

Microsoft accounts can't connect this way. Outlook.com and Hotmail stopped accepting passwords from other apps in
September 2024, and school Microsoft 365 accounts such as Simon's already had. Forward your job emails to a Gmail
account instead, or add them by hand (below).

- For Gmail, the app runs Gmail's own search, so only likely job and networking emails (coffee chats,
  referrals, introductions) are downloaded. Promotions and LinkedIn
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
| `st_recruiting.py` | Entry point: theme, navigation, and the sidebar's inbox, data-sources and creator cards. It loads the five pages and the H-1B table in a background thread while the title page shows |
| `page_welcome.py` | The title page: the hub in one sentence, two buttons in, and a card for each page |
| `page_jobs.py`, `page_international.py`, `page_tracker.py`, `page_network.py`, `page_copilot.py` | The five pages |
| `email_agent.py` | The LangGraph email router |
| `interview_prep.py` | Interview prep packs: what they're written from (the company's news, the posting, the H-1B record) and the writer |
| `copilot.py` | The Copilot's agents, tools, supervisor and router |
| `insights.py` | The two AI briefs |
| `jobs.py`, `companies.py`, `feed.py` | Job-board fetchers, the MBA filter and fit score, the employer list, and the refresh, which runs in a Python process of its own so it never holds up the server |
| `sponsorship.py` | The sponsorship check: finds a posting's visa wording, reads it with the AI (or rules), combines it with H-1B data |
| `h1b.py`, `build_h1b_data.py` | USCIS H-1B data: build, lookup and rankings |
| `news.py` | Federal Register and Google News |
| `network.py` | The networking tracker: company matching, the LinkedIn export reader, what's due next with each contact, and the sample network |
| `inbox.py`, `tracker.py` | Demo inbox, IMAP and `.eml` parsing; the SQLite tracker (applications, contacts and their history) |
| `data/demo_inbox.json`, `data/demo_network.json` | The demo: Jordan's made-up emails and LinkedIn connections |
| `app_data.py`, `config.py`, `ui.py`, `nav.py` | Caching, settings, the dashboard components (page header, stat tiles, cards, Kanban lanes) and their CSS, page registry |
| `.streamlit/config.toml`, `assets/` | The theme (light and dark follow the viewer's system setting; switch in ⋮ → Settings), fonts, the seal and the creator photo. The type follows Rochester's brand: Inter for text, and Source Serif 4 for page titles, standing in for the brand's Ivy Presto, which isn't free; code is in JetBrains Mono. The dashboard layout takes its cues from Lovable's Hybrid Desk Booking template, in Rochester colors. Fill in `CREATOR` in `ui.py` for the sidebar card |

## Limits

- H-1B counts are approvals, not job offers, and past sponsorship doesn't guarantee a role will be sponsored.
  Most postings say nothing about visas, and for those the app has only the employer's record to go on.
- The sponsorship check can misread a posting, so the sentence it relied on is always shown. Check it, and ask
  the recruiter, before ruling a job in or out.
- The job feed covers the 77 employers in `companies.py`, not every company that hires MBAs.
- An interview prep pack is a starting point, written from headlines and, when the job feed has it, the posting
  (or a similar one). Check it before relying on it. Its sponsorship advice is general information, not legal
  advice.
- The JSearch path was tested without a live key. The IMAP path was tested against a local test server that
  behaves like Gmail, not a live account. The LinkedIn import was tested with made-up files in the export's
  format, not a real archive. The demo inbox and network are fictional.
- People are matched to companies by name, so a contact whose LinkedIn company is out of date counts at their
  old employer.
- On Community Cloud the tracker database lives on the app's temporary disk and resets when the app restarts.
