"""📬 Application Tracker: applications tracked automatically from the inbox by the AI email router, which also
logs the recruiters and contacts who write to the student (see the Networking page) and writes a prep pack for each
interview invitation."""
import hashlib
import imaplib
import time
import uuid
from datetime import datetime, timezone

import pandas as pd
import streamlit as st

import nav
from app_data import demo_messages, ensure_demo_synced, network, sync, tracker, workspace
from config import ROCHESTER_TZ
from email_agent import graph_dot
from inbox import LoginRefused, demo_inbox, fetch_imap, imap_host_for, pasted_email, parse_email, server_text
from network import Network, describe
from tracker import STAGES
from ui import (STAGE_COLORS, STAGE_ICONS, ago, brief_header, chip, esc, icon, known_chip, kpis, label, page_header,
                supported, typeset)

ROUTE_LABELS = {"new_application": "🆕 New application", "status_update": "🔄 Status update",
                "networking": "🤝 Networking", "ignore": "🚫 Ignored", "error": "⚠️ Error"}
FILED = ("new_application", "status_update", "networking")  # routes that change the tracker or the network
VISA_NOTE = ("STEM OPT needs a STEM-designated degree (such as Simon's STEM MBA option), a related role and an "
             "employer enrolled in E-Verify. General information, not legal advice: check your own case with your DSO.")
AUTO_SYNC_SECONDS = 120


# ---------------------------------------------------------------- inbox sources

def use_demo():
    if "demo_workspace" not in st.session_state:
        st.session_state.demo_workspace = f"demo-{uuid.uuid4().hex[:12]}"
    st.session_state.workspace = st.session_state.demo_workspace
    st.session_state.inbox_mode = "demo"
    st.session_state.pop("imap", None)


def disconnect():
    use_demo()
    st.session_state.inbox_choice = "Demo inbox"  # a callback runs before the widgets, so it can set one


def reset_demo():
    tracker().delete_workspace(st.session_state.workspace)
    st.session_state.live_delivered = {}
    st.session_state.demo_synced = False
    st.session_state.pop("last_results", None)
    st.session_state.pop("demo_network", None)  # Jordan's sample network comes back too


def deliver_next_email():
    """Demo: the next held-back email 'arrives' now, and this run reads it."""
    pending = [m for m in demo_inbox() if m["live"] and m["id"] not in st.session_state.live_delivered]
    if pending:
        arrived = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        st.session_state.live_delivered[pending[0]["id"]] = arrived
        st.session_state.deliver_now = True


def run_sync(messages: list[dict], label: str) -> None:
    with st.status(label, expanded=True) as box:
        results = sync(messages)
        for message, decision, action in results:
            st.markdown(f"**{esc(message['subject'][:80])}**  \n{ROUTE_LABELS.get(decision['route'], decision['route'])}"
                        f" · {decision.get('category', '').replace('_', ' ')} → {action}")
        box.update(label=f"Read {len(results)} new email{'s' if len(results) != 1 else ''} · tracker up to date"
                   if results else "No new emails", state="complete", expanded=False)
    st.session_state.last_results = [(m["subject"], d["route"], d.get("category", ""), a) for m, d, a in results]
    if any(d.get("category") == "offer" for _, d, _ in results):
        st.balloons()
    changes = [action for _, decision, action in results if decision["route"] in FILED]
    if len(changes) <= 3:
        for action in changes:
            st.toast(action, icon=":material/alt_route:")
    else:  # a first sync: one summary instead of a stack of toasts (the details are in the status box above)
        count = {route: sum(1 for _, d, _ in results if d["route"] == route) for route in FILED}
        st.toast(f"The AI router filed {len(results)} emails: {count['new_application']} new applications, "
                 f"{count['status_update']} status updates, {count['networking']} from contacts",
                 icon=":material/alt_route:")


def imap_workspace(address: str) -> str:
    return "imap-" + hashlib.sha256(address.lower().encode()).hexdigest()[:16]


def imap_messages(creds: dict) -> list[dict]:
    """The connected inbox's job emails that the tracker hasn't read. Ones it has read aren't downloaded again."""
    skip = creds.setdefault("skip", set())
    skip |= tracker().seen_email_ids(imap_workspace(creds["address"]))
    return fetch_imap(creds["address"], creds["password"], creds["host"], days=creds["days"], skip=skip)


@st.fragment(run_every=AUTO_SYNC_SECONDS)
def auto_sync():
    """Connected inbox: check for new mail every two minutes while the page is open."""
    if st.session_state.get("inbox_mode") != "imap" or "imap" not in st.session_state:
        return
    last = st.session_state.get("last_sync", 0)
    if time.time() - last >= AUTO_SYNC_SECONDS - 5:
        try:
            results = sync(imap_messages(st.session_state.imap))
        except (imaplib.IMAP4.error, OSError) as err:
            st.caption(f":material/sync_problem: Auto-sync failed ({type(err).__name__}). It will try again.")
            return
        if results:
            st.session_state.last_results = [(m["subject"], d["route"], d.get("category", ""), a)
                                             for m, d, a in results]
            st.rerun()
    st.caption(f":material/sync: Auto-sync every 2 minutes · last checked {ago(pd.Timestamp(last, unit='s', tz='UTC'))}")


def inbox_panel():
    mode = st.session_state.inbox_mode
    with st.container(border=True, key="card-inbox"):
        left, right = st.columns([1.1, 2], gap="large")
        with left:
            st.html(label("Inbox", "mail", "Where the AI email router reads from"))
            # Set through session state, not default=, so Disconnect can switch it back to the demo
            st.session_state.setdefault("inbox_choice", "Demo inbox" if mode == "demo" else "My inbox")
            choice = st.segmented_control("Inbox", ["Demo inbox", "My inbox"], label_visibility="collapsed",
                                          key="inbox_choice")
            if choice == "Demo inbox" and mode != "demo":
                use_demo()
                st.rerun()
        with right:
            if choice == "My inbox" and mode != "imap":
                connect_form()
            elif mode == "imap":
                creds = st.session_state.imap
                st.markdown(f"Connected to **{esc(creds['address'])}** (read-only). New application emails are "
                            "read and filed automatically.")
                cols = st.columns(2)
                if cols[0].button("Sync now", icon=":material/sync:", width="stretch"):
                    try:
                        with st.spinner("Checking your inbox…"):
                            messages = imap_messages(creds)
                    except (imaplib.IMAP4.error, OSError) as err:
                        st.error(f"Couldn't check the mailbox ({type(err).__name__}: {server_text(err)}).")
                    else:
                        run_sync(messages, "Reading new emails with the AI email router…")
                cols[1].button("Disconnect", icon=":material/link_off:", width="stretch", on_click=disconnect)
                auto_sync()
            else:
                left_count = sum(1 for m in demo_inbox() if m["live"] and m["id"] not in st.session_state.live_delivered)
                st.markdown("Sample emails from **Jordan**, a made-up Simon MBA student, read by the same AI that "
                            "reads a real inbox. Deliver new mail to watch the tracker update itself.")
                cols = st.columns([1.4, 1])
                cols[0].button(f"Simulate new mail ({left_count} left)", icon=":material/mark_email_unread:",
                               type="primary", width="stretch", disabled=left_count == 0, on_click=deliver_next_email)
                cols[1].button("Reset demo", icon=":material/restart_alt:", width="stretch", on_click=reset_demo)


def connect_form():
    st.markdown("Connect a mailbox over IMAP to track your real applications. Gmail, Yahoo and iCloud need an "
                "**app password**, not your normal password: turn on 2-Step Verification, then create one in your "
                "account's security settings. Microsoft accounts (Outlook.com, Hotmail, and school email like "
                "Simon's) no longer accept passwords from other apps, so forward your job emails to a Gmail account "
                "or paste them under **Add an email**. The password is kept for this session only, never saved, "
                "and your mail is only read, never changed.")
    with st.form("imap_connect"):  # not "imap": a form's key is a session-state key too, and "imap" holds the login
        cols = st.columns([1.4, 1.2, 0.8])
        address = cols[0].text_input("Email address", placeholder="you@gmail.com")
        password = cols[1].text_input("App password", type="password")
        days = cols[2].selectbox("Look back", [30, 60, 90], index=1, format_func=lambda d: f"{d} days")
        host = st.text_input("IMAP server (optional)", placeholder="filled in for Gmail, Yahoo and iCloud")
        submitted = st.form_submit_button("Connect and sync", icon=":material/link:", type="primary")
    if not submitted:
        return
    address = address.strip()
    if not address or not password.strip():
        st.warning("Enter your email address and an app password.")
        return
    host = host.strip() or imap_host_for(address)
    creds = {"address": address, "password": password, "host": host, "days": days}
    try:
        with st.spinner(f"Signing in to {host} and finding your job emails…"):
            messages = imap_messages(creds)
    except LoginRefused as err:
        advice = ("Microsoft accounts no longer accept passwords from other apps: forward your job emails to a Gmail "
                  "account, or paste them under **Add an email**." if "office365" in host or "outlook" in host else
                  "Check the address, and use an app password rather than your account password.")
        st.error(f"{host} turned down the sign-in ({err}). {advice}")
        return
    except (imaplib.IMAP4.error, OSError) as err:
        st.error(f"Couldn't read the mailbox on {host} ({type(err).__name__}: {server_text(err)}). Check the IMAP "
                 "server name.")
        return
    st.session_state.imap = creds
    st.session_state.workspace = imap_workspace(address)
    st.session_state.inbox_mode = "imap"
    run_sync(messages, f"Reading {len(messages)} job email{'s' if len(messages) != 1 else ''} with the AI email "
                       "router…")
    if not messages:
        st.toast(f"Connected. No new job emails in the last {days} days; new ones are picked up automatically.",
                 icon=":material/inbox:")
    st.rerun()


# ---------------------------------------------------------------- the board

def app_card(app, stage: str, order: int, people: Network, prepped: bool = False) -> str:
    platform = chip(app.platform, "gray") if app.platform else ""
    prep = (f'<span class="sch-chip gold" title="The email router wrote an interview prep pack for this: see Interview '
            f'prep, below the board.">{icon("auto_awesome")}Interview prep</span>' if prepped and stage == "Interview"
            else "")
    works, _ = people.at(app.company)
    known = (known_chip(f"You know {len(works)}", "\n".join(describe(p) for p in works))
             if works and stage != "Rejected" else "")
    origin = chip("from dashboard", "gold") if app.created_by == "dashboard" else ""
    next_step = (f'<div class="next">{icon("arrow_forward")}<span>{esc(app.next_step)}</span></div>'
                 if app.next_step and stage != "Rejected" else "")
    return (f'<div class="sch-app" style="--stage:{STAGE_COLORS[stage]}; --i:{order}">'
            f'<div class="t">{esc(app.company)}</div><div class="r">{esc(app.role or "Role not stated")}</div>'
            f'<div class="row">{icon("schedule")}Updated {ago(app.last_update)}</div>{platform}{origin}{prep}'
            f'{known}{next_step}</div>')


def board(apps: pd.DataFrame, people: Network, packs: dict[int, dict]):
    """One column per stage, like a Kanban board: a tinted lane with a count, and a card per application."""
    for i, (column, stage) in enumerate(zip(st.columns(len(STAGES), gap="small"), STAGES)):
        cards = apps[apps["status"] == stage]
        items = ("".join(app_card(app, stage, j, people, int(app.id) in packs)
                         for j, app in enumerate(cards.itertuples()))
                 or '<div class="none">None yet</div>')
        column.html(f'<div class="sch-col" style="--stage:{STAGE_COLORS[stage]}; --i:{i}"><div class="head">'
                    f'{icon(STAGE_ICONS[stage])}{stage}<span class="n">{len(cards)}</span></div>{items}</div>')


# ---------------------------------------------------------------- interview prep

def prep_part(icon_name: str, title: str, body: str) -> str:
    return f'<div class="h">{icon(icon_name)}{typeset(title)}</div>{body}'


def prep_meta(app, pack: dict) -> str:
    items = [("event", pack.get("interview") or "Interview"), ("work", app.role or "Role not stated"),
             ("bolt", f"Written by the email router {ago(pack.get('written_at'))}")]
    return ('<div class="sch-prep-meta">'
            + "".join(f"<span>{icon(name)}{typeset(text)}</span>" for name, text in items) + "</div>")


def prep_company(company: str, pack: dict) -> str:
    """The pack's company half: the news worth knowing, and talking points for 'Why this company?'."""
    news = "".join(f'<li><a href="{esc(item["link"])}" target="_blank">{typeset(item["title"])}</a> '
                   f'<span class="src">{esc(item["source"])}{" · " + esc(item["date"]) if item["date"] else ""}</span>'
                   f'<div>{typeset(item["takeaway"])}</div></li>' for item in pack.get("news", []))
    why = "".join(f"<li>{typeset(point)}</li>" for point in pack.get("why_company", []))
    return (prep_part("newspaper", "In the news", f'<ul class="news">{news}</ul>' if news else
                      f'<p class="none">{typeset("No recent headlines about the company’s business.")}</p>')
            + prep_part("favorite", f"Why {company}?", f"<ul>{why}</ul>"))


def prep_visa(pack: dict) -> str:
    """How to answer 'Will you need sponsorship?', with the employer's H-1B record."""
    record = pack.get("h1b") or {}
    if record.get("found"):
        line = f"{record['approvals']:,} H-1B approvals in FY{record['year']}, {record['new_hires']:,} of them new hires"
        stats = chip(record["tier"], "green" if record["approvals"] >= 10 else "gray") + f"<span>{typeset(line)}</span>"
    else:
        stats = chip("No H-1B record found", "gray") + f"<span>{typeset('under this name, FY2019–FY2022')}</span>"
    return prep_part("flight_takeoff", '"Will you need sponsorship?"',
                     f'<div class="visa"><div class="rec">{stats}</div>'
                     f'<blockquote>{typeset(pack.get("sponsorship_answer", ""))}</blockquote>'
                     f'<p>{typeset(pack.get("sponsorship_tip", ""))}</p></div>'
                     f'<div class="note">{typeset(VISA_NOTE)}</div>')


def prep_role(pack: dict, company: str) -> str:
    """The pack's role half: what the role asks for, and the questions likely to come up."""
    posting = pack.get("posting")
    if posting:
        where = "From the posting" if posting["same"] else f"From a similar {company} posting"
        source = (f'{typeset(where)}: <a href="{esc(posting["url"])}" target="_blank">'
                  f'{typeset(posting["title"])} ↗</a>')
    else:
        source = typeset("Typical for this kind of role: the posting isn't in the app's job feed.")
    asks = "".join(f"<li>{typeset(item[:1].upper() + item[1:])}</li>" for item in pack.get("role_asks", []))
    questions = "".join(f'<div class="q"><b>{typeset(q["question"])}</b><span>{typeset(q["tip"])}</span></div>'
                        for q in pack.get("questions", []))
    return (prep_part("checklist", "What the role asks for", f'<ul>{asks}</ul><div class="src">{source}</div>')
            + prep_part("quiz", "Likely questions", questions))


def prep_section(apps: pd.DataFrame, packs: dict[int, dict]):
    """The prep packs the email router wrote for interview invitations, for the applications at the Interview stage.
    The newest comes first, and is shown at once when an invitation brings it."""
    ready = sorted((app for app in apps.itertuples() if app.status == "Interview" and int(app.id) in packs),
                   key=lambda app: packs[int(app.id)].get("invited_on") or "", reverse=True)
    if not ready:
        return
    by_id = {int(app.id): app for app in ready}
    newest = (int(ready[0].id), packs[int(ready[0].id)].get("invited_on"))
    if st.session_state.get("prep_newest") != newest or st.session_state.get("prep_pick") not in by_id:
        st.session_state.prep_newest = newest  # a new invitation's pack (or a reset demo's): show it
        st.session_state.prep_pick = newest[0]
    st.subheader("Interview prep", anchor=False)
    with st.container(key="brief_prep"):
        head, controls = st.columns([2.3, 1], vertical_alignment="center")
        with controls:
            if len(by_id) > 1:
                st.segmented_control("Interview", list(by_id), format_func=lambda i: by_id[i].company,
                                     key="prep_pick", label_visibility="collapsed")
            visa = st.toggle("International student", value=True, key="prep_visa",
                             help="Adds how to answer “Will you need sponsorship?”, with the employer’s H-1B record")
        app = by_id.get(st.session_state.get("prep_pick"), ready[0])
        pack = packs[int(app.id)]
        head.html(brief_header(f"Your interview prep: {app.company}") + prep_meta(app, pack))
        left, right = st.columns(2, gap="large")
        left.html(f'<div class="sch-prep">{prep_company(app.company, pack)}{prep_visa(pack) if visa else ""}</div>')
        right.html(f'<div class="sch-prep">{prep_role(pack, app.company)}</div>')


def timeline(apps: pd.DataFrame):
    labels = {f"{a.company} · {a.role or 'role not stated'}": a.id for a in apps.itertuples()}
    picked = st.selectbox("Application", list(labels), label_visibility="collapsed")
    if not picked:
        return
    app_id = labels[picked]
    app = apps[apps["id"] == app_id].iloc[0]
    events = tracker().events(workspace(), app_id)
    left, right = st.columns([2, 1], gap="large")
    with left:
        steps = []
        for i, event in enumerate(events.itertuples()):
            color = STAGE_COLORS.get(event.status, "#8A94AD")
            mark = icon(STAGE_ICONS[event.status]) if event.status in STAGE_ICONS else ""
            steps.append(f'<div class="sch-ev" style="--stage:{color}; --i:{i}"><b>{mark}{esc(event.status)}</b>'
                         f'<div class="r">{esc(event.summary)}</div>'
                         f'<div class="when">{event.happened_on.tz_convert(ROCHESTER_TZ):%b %d, %Y} · '
                         f'{"from an email" if event.email_id else "added here"}</div></div>')
        st.html(f'<div class="sch-tl">{"".join(steps)}</div>')
    with right, st.container(border=True, key="card-app"):
        st.html(label(app["company"], "work", app["role"] or ""))
        if app["job_url"]:
            st.link_button("Open posting", app["job_url"], icon=":material/open_in_new:")
        new_stage = st.selectbox("Fix the stage", STAGES, index=STAGES.index(app["status"]),
                                 help="If the AI filed an email wrongly, move the application here.")
        if new_stage != app["status"] and st.button("Update stage", icon=":material/edit:"):
            now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
            tracker().set_status(workspace(), int(app_id), new_stage, now)
            tracker().add_event(workspace(), int(app_id), now, new_stage, f"Moved to {new_stage} by hand")
            st.rerun()


def follow_ups(apps: pd.DataFrame):
    now = pd.Timestamp.now(tz="UTC")
    quiet = apps[apps["status"].isin(["Applied", "Assessment", "Interview"])].copy()
    quiet["days"] = (now - quiet["last_update"]).dt.days
    quiet = quiet[quiet["days"] >= 10].sort_values("days", ascending=False)
    if quiet.empty:
        st.success("Nothing has gone quiet for 10+ days. 🎉")
        return
    with st.container(border=True, key="card-followups"):
        st.html(label(f"{len(quiet)} gone quiet", "alarm",
                      "Open applications with no email for 10 days or more. A short, polite follow-up often helps."))
        for app in quiet.itertuples():
            cols = st.columns([3, 1.3], vertical_alignment="center")
            cols[0].markdown(f"**{esc(app.company)}** · {esc(app.role or 'role not stated')}  \n"
                             f"{app.status} · no news for **{app.days} days**")
            if cols[1].button("Draft a follow-up", key=f"follow-{app.id}", icon=":material/edit_note:",
                              width="stretch"):
                st.session_state.copilot_queue = (f"Draft a short follow-up email for my {app.role or ''} application "
                                                   f"at {app.company}. It's been {app.days} days since the last update.")
                st.switch_page(nav.PAGES["copilot"])


def add_email():
    st.html(label("Add an email", "forward_to_inbox", "Paste an email you received, or upload it as an .eml file "
                  "(in Gmail: ⋮ → Download message). The same AI router reads it and files it."))
    text = st.text_area("Email", height=160, label_visibility="collapsed",
                        placeholder="From: Recruiting <jobs@company.com>\nSubject: Interview invitation\n\nHi …")
    upload = st.file_uploader("Or upload an .eml file", type=["eml"])
    if st.button("Read it with AI", icon=":material/auto_awesome:", type="primary", disabled=not (text.strip() or upload)):
        message = parse_email(upload.getvalue()) if upload else pasted_email(text)
        run_sync([message], "Reading the email…")
        if not st.session_state.get("last_results"):
            st.info("This email was already in the tracker.")


def how_it_works():
    st.html(label("A LangGraph router reads every email", "account_tree",
                  "Keyword pre-filter, then a router LLM, then a specialist extractor and, for an interview "
                  "invitation, a prep writer"))
    st.graphviz_chart(graph_dot(), **supported(st.graphviz_chart, width="stretch"))
    left, right = st.columns(2, gap="large")
    left.markdown(
        "1. A keyword pre-filter drops mail that can't be about an application (no AI call needed).\n"
        "2. The **router LLM** classifies the email with structured output: *application received, "
        "assessment, interview, offer, rejection, networking, other job email,* or *not job-related*.\n"
        "3. It hands the email to a **specialist node**: the new-application extractor (company, role, "
        "location, platform), the status-update extractor (company, role, next step, date, who signed it) "
        "or the contact extractor (name, company, title, what they wrote about, next step).\n"
        "4. An **interview invitation** goes on to the **interview prep writer**. It gathers the company's "
        "recent headlines (Google News), its posting in the job feed and its USCIS H-1B record, then two LLM "
        "calls at once write the pack under **Interview prep**: the news, what the role asks for, likely "
        "questions, *Why this company?* and how to answer *Will you need sponsorship?*")
    right.markdown(
        "5. Plain code, not the AI, writes the result: it matches the email to an existing application "
        "(same company, closest role title) or creates one, and never moves an application backwards.\n"
        "6. Emails from people (a recruiter's outreach, an alum's reply, a referral) take a **networking** "
        "route: the person is added to your network on the **Networking** page, or moved along there. A "
        "recruiter who signs an application email is added too.\n"
        "7. Emails are processed in parallel and applied in the order they arrived.\n\n"
        "Every decision is logged under **AI activity**, and you can fix a stage by hand under **Timeline**.")


# ---------------------------------------------------------------- page

def tracker_stats(store, apps: pd.DataFrame | None = None, log: pd.DataFrame | None = None) -> str:
    apps = store.applications(workspace()) if apps is None else apps
    log = store.email_log(workspace()) if log is None else log
    responded = apps[apps["status"].isin(["Assessment", "Interview", "Offer", "Rejected"])]
    applied = apps[apps["status"] != "Saved"]
    return kpis([("send", "blue", f"{len(applied)}", "Applications", "sent, past the Saved stage"),
                 ("pending_actions", "violet", f"{int(apps['status'].isin(['Applied', 'Assessment', 'Interview']).sum())}",
                  "Active", "applied, assessment or interview"),
                 ("forum", "amber", f"{int((apps['status'] == 'Interview').sum())}", "Interviews", "scheduled or done"),
                 ("celebration", "green", f"{int((apps['status'] == 'Offer').sum())}", "Offers", "congratulations!"),
                 ("percent", "navy", f"{len(responded) / len(applied):.0%}" if len(applied) else "–", "Response rate",
                  "employers who wrote back"),
                 ("alt_route", "red", f"{len(log)}", "Emails read by AI", "filed by the email router")], live=True)


def render():
    workspace()
    if "demo_workspace" not in st.session_state and st.session_state.inbox_mode == "demo":
        st.session_state.demo_workspace = st.session_state.workspace
    st.session_state.setdefault("live_delivered", {})
    store = tracker()

    if st.session_state.inbox_mode == "imap":
        status = ("Connected · syncs every 2 min", "green", "")
    else:
        status = ("Demo inbox", "amber", "science")
    st.html(page_header("Application Tracker", "Apply anywhere. An AI email router reads your inbox, moves each "
                        "application from Applied to Interview to Offer and writes your interview prep, with no "
                        "typing.", *status))
    banner = st.empty()
    banner.html(tracker_stats(store))
    inbox_panel()
    if st.session_state.inbox_mode == "demo":
        first_read = ensure_demo_synced(lambda m: run_sync(m, "Reading Jordan's inbox with the AI email router…"))
        if not first_read and st.session_state.pop("deliver_now", False):
            run_sync(demo_messages(), "📨 New mail arrived · the AI router is reading it…")

    apps = store.applications(workspace())
    log = store.email_log(workspace())
    packs = store.preps(workspace())
    banner.html(tracker_stats(store, apps, log))  # again, with the numbers after any sync above

    st.subheader("Your pipeline", anchor=False)
    if apps.empty:
        st.info("No application emails found yet. New ones are added here automatically, and you can save jobs from "
                "**Jobs of the Week**." if st.session_state.inbox_mode == "imap" else
                "No applications yet. Connect your inbox, or save jobs from **Jobs of the Week**.")
    else:
        board(apps, network(), packs)
        prep_section(apps, packs)

    tabs = st.tabs([":material/alt_route: AI activity", ":material/timeline: Timeline", ":material/alarm: Follow-ups",
                    ":material/add: Add an email", ":material/account_tree: How it works"])
    with tabs[0]:
        if log.empty:
            st.caption("No emails read yet.")
        else:
            log["sender"] = log["sender"].str.replace(r"\s*<.*>", "", regex=True)
            log["decision"] = log["route"].map(ROUTE_LABELS).fillna(log["route"])
            log["category"] = log["category"].str.replace("_", " ")
            log["received"] = log["received"].dt.tz_convert(ROCHESTER_TZ)  # stored in UTC
            with st.container(border=True, key="card-activity"):
                st.html(label(f"{len(log)} emails read", "alt_route",
                              "Newest first: what the AI email router decided for each one, and why"))
                st.dataframe(
                    log[["received", "sender", "subject", "action", "decision", "category", "reason"]],
                    hide_index=True, width="stretch", height=420, column_config={
                        "received": st.column_config.DatetimeColumn("Received", format="MMM D, h:mm a", width=124),
                        "sender": st.column_config.TextColumn("From", width=140),
                        "subject": st.column_config.TextColumn("Subject", width=230),
                        "action": st.column_config.TextColumn("What happened", width=240),
                        "decision": st.column_config.TextColumn("Router decision", width=150),
                        "category": st.column_config.TextColumn("Category", width=110),
                        "reason": st.column_config.TextColumn("Why (from the router)", width="large")})
    with tabs[1]:
        if apps.empty:
            st.caption("No applications yet.")
        else:
            timeline(apps)
    with tabs[2]:
        follow_ups(apps)
    with tabs[3], st.container(border=True, key="card-add-email"):
        add_email()
    with tabs[4], st.container(border=True, key="card-how"):
        how_it_works()
