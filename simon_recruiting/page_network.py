"""🤝 Networking: who the student knows at each company, and a coffee-chat board the inbox keeps current.

Connections come from LinkedIn's own export (LinkedIn has no API that lets an app read them: see network.py). The AI
email router adds recruiters and the people who write back, and the Career Copilot drafts outreach and thank-you
notes, which the student sends themselves."""
from datetime import datetime, time, timezone

import pandas as pd
import streamlit as st

import nav
from app_data import ensure_demo_synced, job_feed, tracker, workspace
from config import ROCHESTER_TZ, today_local
from network import FOLLOW_UP_DAYS, Network, describe, next_steps, profile_url, read_linkedin_export
from tracker import ACTIVE, NETWORK_STAGES, TOUCH_KINDS
from ui import (NETWORK_COLORS, NETWORK_ICONS, STAGE_COLORS, ago, chip, esc, icon, initials, kpis, label, page_header,
                tone_for, typeset)

TOUCHES = {"message_sent": ("You reached out", "send"), "email_received": ("They wrote", "mail"),
           "chat": ("Coffee chat", "coffee"), "thank_you": ("Thank-you sent", "volunteer_activism"),
           "referral": ("Referral", "handshake"), "note": ("Note", "edit_note"), "moved": ("Moved", "swap_horiz")}
LOG_CHOICES = {"I reached out": "message_sent", "They replied": "email_received", "We had a coffee chat": "chat",
               "I sent a thank-you": "thank_you", "They referred me": "referral", "Just a note": "note"}
SOURCES = {"linkedin": "LinkedIn", "sample": "LinkedIn (sample)", "email": "From your inbox", "manual": "Added by hand"}
OFF_BOARD = "Off the board"
LANE_LIMIT = 8
VIEWS = ["Everyone", "At companies hiring", "Where I've applied", "On the board"]


# ---------------------------------------------------------------- facts about each contact

def company_facts(net: Network, jobs: pd.DataFrame, apps: pd.DataFrame) -> tuple[dict, dict]:
    """Contact id -> open MBA roles at their company, and contact id -> the student's application there
    (status, company, role), an open one first."""
    roles, applied = {}, {}
    if not jobs.empty:
        for company, count in jobs["company"].value_counts().items():
            works, about = net.at(company)
            for person in works + about:
                roles[person["id"]] = roles.get(person["id"], 0) + int(count)
    ranked = apps.assign(closed=apps["status"].isin(["Rejected"])).sort_values(["closed", "last_update"],
                                                                                ascending=[True, False])
    for app in ranked.itertuples():
        works, about = net.at(app.company)
        for person in works + about:
            applied.setdefault(person["id"], (app.status, app.company, app.role))
    return roles, applied


def is_due(steps: dict, contact_id) -> bool:
    return steps.get(contact_id, ("", False))[1]


def network_stats(contacts: pd.DataFrame, steps: dict, roles: dict, applied: dict) -> str:
    stage = dict(zip(contacts["id"], contacts["stage"]))
    due = [contact_id for contact_id in steps if is_due(steps, contact_id)]
    follow_ups = sum(1 for contact_id in due if stage.get(contact_id) == "Reached out")
    return kpis([
        ("group", "blue", f"{len(contacts):,}", "Contacts", "LinkedIn connections and people from your inbox"),
        ("domain", "violet", f"{len(roles):,}", "At companies hiring", "with MBA roles open in the jobs feed"),
        ("work", "amber", f"{len(applied):,}", "Where you've applied", "at companies in your tracker"),
        ("coffee", "green", f"{int(contacts['stage'].isin(['Chatted', 'Referred']).sum())}", "Coffee chats",
         "had one, or got a referral"),
        ("schedule_send", "red", f"{follow_ups}", "Follow-ups due", f"no reply in {FOLLOW_UP_DAYS}+ days"),
        ("volunteer_activism", "navy", f"{len(due) - follow_ups}", "Thank-you notes due",
         "after a coffee chat or a referral")], live=True)


# ---------------------------------------------------------------- the board

def role_line(person) -> str:
    line = " · ".join(part for part in (person["title"], person["company"]) if part)
    return line + (f" · about {person['regarding']}" if person.get("regarding") else "")


def relationship_chip(relationship: str) -> str:
    if not relationship:
        return ""
    tone = "gold" if "alum" in relationship.lower() else "violet" if relationship.lower() == "recruiter" else "gray"
    return chip(relationship, tone)


def when_line(person) -> str:
    if pd.notna(person["last_touch"]):
        return f"Last contact {ago(person['last_touch'])}"
    connected = pd.to_datetime(person["connected_on"], errors="coerce")
    return f"Connected {connected:%b %Y}" if pd.notna(connected) else ""


def person_card(person: dict, order: int, step: tuple[str, bool], application) -> str:
    text, due = step
    tags = relationship_chip(person["relationship"])
    if person["source"] == "email":
        tags += chip("From your inbox", "")
    if application:
        tags += chip(f"Application: {application[0]}", "gray")
    nxt = (f'<div class="next{" due" if due else ""}">{icon("priority_high" if due else "arrow_forward")}'
           f'<span>{esc(text)}</span></div>' if text else "")
    when = when_line(person)
    return (f'<div class="sch-app" style="--stage:{NETWORK_COLORS[person["stage"]]}; --i:{order}" '
            f'title="{esc(describe(person))}"><div class="t">{esc(person["name"])}</div>'
            f'<div class="r">{esc(role_line(person))}</div>'
            + (f'<div class="row">{icon("schedule")}{esc(when)}</div>' if when else "")
            + f'{tags}{nxt}</div>')


def board(contacts: pd.DataFrame, steps: dict, applied: dict):
    """One lane per stage of a coffee chat, most urgent first: a follow-up or thank-you that's due, then the latest."""
    on_board = contacts[contacts["stage"].isin(NETWORK_STAGES)]
    for i, (column, stage) in enumerate(zip(st.columns(len(NETWORK_STAGES), gap="small"), NETWORK_STAGES)):
        lane = on_board[on_board["stage"] == stage]
        lane = lane.assign(due=[is_due(steps, c) for c in lane["id"]]).sort_values(["due", "last_touch"],
                                                                                    ascending=[False, False])
        cards = "".join(person_card(person, j, steps.get(person["id"], ("", False)), applied.get(person["id"]))
                        for j, person in enumerate(lane.head(LANE_LIMIT).to_dict("records")))
        items = cards or '<div class="none">None yet</div>'
        more = (f'<div class="more">+{len(lane) - LANE_LIMIT} more under Who you know</div>'
                if len(lane) > LANE_LIMIT else "")
        column.html(f'<div class="sch-col" style="--stage:{NETWORK_COLORS[stage]}; --i:{i}"><div class="head">'
                    f'{icon(NETWORK_ICONS[stage])}{stage}<span class="n">{len(lane)}</span></div>{items}{more}</div>')


# ---------------------------------------------------------------- one contact: history, next step, drafts

def contact_labels(contacts: pd.DataFrame, steps: dict) -> dict[int, str]:
    """id -> 'Taylor Brooks · Amazon · Reached out', people on the board first (what's due at the top), then
    everyone else."""
    ranked = contacts.assign(on=contacts["stage"].isin(NETWORK_STAGES),
                             due=[is_due(steps, c) for c in contacts["id"]])
    ranked = ranked.sort_values(["due", "on", "last_touch"], ascending=[False, False, False], na_position="last")
    return {int(person.id): " · ".join(part for part in (person.name, person.company, person.stage) if part)
            for person in ranked.itertuples()}


def open_contact(contact_id: int):
    st.session_state.contact_wanted = contact_id


def ask_copilot(request: str):
    st.session_state.copilot_queue = request
    st.switch_page(nav.PAGES["copilot"])


def draft_request(person: dict, days: int | None, thanks_due: bool) -> tuple[str, str]:
    """The button for what the student most likely needs to write next, and what it asks the Copilot."""
    who = f"{person['name']} at {person['company']}" if person["company"] else person["name"]
    stage = person["stage"]
    if stage == "Reached out":
        waited = f" I reached out {days} days ago and haven't heard back." if days else ""
        return "Draft a follow-up", f"Draft a short, polite follow-up to {who}.{waited}"
    if stage == "In touch":
        return "Draft a reply", f"Draft a reply to {who}'s last email."
    if stage in ("Chatted", "Referred") and thanks_due:
        reason = "the referral" if stage == "Referred" else "our coffee chat"
        return "Draft a thank-you", f"Draft a thank-you note to {who} for {reason}."
    if stage in ("Chatted", "Referred"):
        return "Draft an update", f"Draft a short update to {who} on how my search is going since we talked."
    return "Draft outreach", f"Draft a short LinkedIn message to {who} asking for a 15-minute coffee chat."


def timeline(person: dict, history: pd.DataFrame):
    steps = []
    connected = pd.to_datetime(person["connected_on"], errors="coerce")
    if person["source"] in ("linkedin", "sample") and pd.notna(connected):
        steps.append(f'<div class="sch-ev" style="--stage:#8A94AD; --i:0"><b>{icon("link")}Connected on LinkedIn</b>'
                     f'<div class="when">{connected:%b} {connected.day}, {connected.year}</div></div>')
    for event in history.itertuples():
        name, mark = TOUCHES.get(event.kind, (event.kind, "chat"))
        stage = TOUCH_KINDS.get(event.kind)
        color = NETWORK_COLORS.get(stage, "#8A94AD")
        local = event.happened_on.tz_convert(ROCHESTER_TZ)
        summary = f'<div class="r">{esc(event.summary)}</div>' if event.summary else ""
        steps.append(f'<div class="sch-ev" style="--stage:{color}; --i:{len(steps)}"><b>{icon(mark)}{esc(name)}</b>'
                     f'{summary}<div class="when">{local:%b} {local.day}, {local.year} · '
                     f'{"from an email" if event.email_id else "logged here"}</div></div>')
    if not steps:
        st.caption("Nothing logged yet. Use **Log what happened** when you reach out or talk.")
        return
    st.html(f'<div class="sch-tl">{"".join(steps)}</div>')


def likely_log(stage: str, step: str, due: bool) -> str:
    """What the student most likely has to log next, so the form starts on it."""
    if "thank" in step.lower():
        return "I sent a thank-you"
    if stage == "Reached out" and not due:
        return "They replied"
    return "We had a coffee chat" if stage == "In touch" else "I reached out"


def contact_panel(contacts: pd.DataFrame, touches: pd.DataFrame, steps: dict, applied: dict):
    labels = contact_labels(contacts, steps)  # the options are ids, so moving someone keeps them picked
    wanted = st.session_state.pop("contact_wanted", None)
    if wanted in labels:
        st.session_state.contact_select = wanted
    if st.session_state.get("contact_select") not in labels:
        st.session_state.contact_select = next(iter(labels))
    contact_id = st.selectbox("Contact", list(labels), format_func=labels.get, key="contact_select",
                              label_visibility="collapsed",
                              help="People on your coffee-chat board come first, with what's due at the top.")
    person = contacts[contacts["id"] == contact_id].iloc[0].to_dict()
    history = touches[touches["contact_id"] == contact_id]
    store, ws = tracker(), workspace()
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    left, right = st.columns([1.5, 1], gap="large")
    with left:
        timeline(person, history)
    with right, st.container(border=True, key="card-contact"):
        st.html(label(person["name"], "person", role_line(person))
                + f'<div>{relationship_chip(person["relationship"])}{chip(SOURCES.get(person["source"], ""), "gray")}'
                + (chip(f"Application: {applied[contact_id][0]}", "gray") if contact_id in applied else "")
                + "</div>")
        text, due = steps.get(contact_id, ("", False))
        if text:
            st.html(f'<div class="sch-sub">{icon("priority_high" if due else "arrow_forward")} Next: '
                    f'<b>{typeset(text)}</b></div>')
        days = (pd.Timestamp.now(tz="UTC") - person["last_touch"]).days if pd.notna(person["last_touch"]) else None
        button, request = draft_request(person, days, due and person["stage"] in ("Chatted", "Referred"))
        cols = st.columns(2)
        if cols[0].button(button, icon=":material/edit_note:", type="primary", width="stretch",
                          key=f"draft-{contact_id}"):
            ask_copilot(request)
        if person["profile_url"]:
            cols[1].link_button("LinkedIn", person["profile_url"], icon=":material/open_in_new:", width="stretch")

        options = NETWORK_STAGES + [OFF_BOARD]
        current = person["stage"] or OFF_BOARD
        move = st.selectbox("Stage", options, index=options.index(current), key=f"stage-{contact_id}",
                            help="Emails from them move them along on their own; move them by hand here.")
        if move != current and st.button("Move", icon=":material/swap_horiz:", key=f"move-{contact_id}"):
            store.set_contact_stage(ws, contact_id, "" if move == OFF_BOARD else move, now)
            st.rerun()

        with st.form(f"log-{contact_id}", clear_on_submit=True, border=False):
            st.html(label("Log what happened", "add_circle"))
            choices = list(LOG_CHOICES)
            kind = st.selectbox("What happened", choices, index=choices.index(likely_log(person["stage"], text, due)),
                                label_visibility="collapsed")
            cols = st.columns([1, 1.4])
            day = cols[0].date_input("When", value=today_local(), max_value=today_local(),
                                     label_visibility="collapsed")
            note = cols[1].text_input("Note", placeholder="A line to remember", label_visibility="collapsed")
            if st.form_submit_button("Log it", icon=":material/check:"):
                when = datetime.combine(day, time(12), ROCHESTER_TZ).astimezone(timezone.utc).isoformat()
                stage = store.add_touchpoint(ws, contact_id, when, LOG_CHOICES[kind], note.strip())
                st.toast(f"Logged for {person['name']}" + (f" · now {stage}" if stage != person["stage"] else ""),
                         icon=":material/check_circle:")
                st.rerun()

        notes = st.text_area("Notes", value=person["notes"], key=f"notes-{contact_id}", height=90,
                             placeholder="What you talked about, who they suggested you meet, …")
        if notes != person["notes"] and st.button("Save notes", icon=":material/save:", key=f"save-{contact_id}"):
            store.update_contact(ws, contact_id, notes=notes.strip())
            st.rerun()


# ---------------------------------------------------------------- who you know, by company

def firm_card(company: str, works: list[dict], about: list[dict], roles: int, application, order: int) -> str:
    """One company: the people who work there, then recruiters elsewhere who wrote to the student about it."""
    facts = [f"{len(works)} {'person' if len(works) == 1 else 'people'}"] if works else []
    if about:
        facts.append(f"{len(about)} recruiter{'s' if len(about) != 1 else ''}")
    people = works + [{**p, "title": " at ".join(filter(None, (p["title"] or p["relationship"] or "Recruiter",
                                                                p["company"])))} for p in about]  # 'Recruiter at X'
    if roles:
        facts.append(f"{roles} open MBA role{'s' if roles != 1 else ''}")
    where = {"Saved": "Saved in your tracker", "Applied": "You applied"}.get(application, f"You applied · {application}")
    status = f'<span style="color:{STAGE_COLORS[application]}">●</span> {where}' if application else ""
    names = "".join(f"<li>{esc(p['name'])} <span>{esc(p['title'] or p['relationship'])}</span></li>"
                    for p in people[:3])
    names += f"<li><span>and {len(people) - 3} more</span></li>" if len(people) > 3 else ""
    return (f'<div class="sch-firm" style="--i:{order}"><div class="top"><div class="logo t-{tone_for(company)}">'
            f'{esc(initials(company))}</div><div><div class="co">{esc(company)}</div><div class="meta">'
            f'{" · ".join(facts)}</div></div></div>'
            + (f'<div class="meta" style="margin-top:.45rem">{status}</div>' if status else "")
            + f"<ul>{names}</ul></div>")


def firms(net: Network, jobs: pd.DataFrame, apps: pd.DataFrame) -> str:
    """Companies where the student knows someone: where they've applied first, then by how many roles are open."""
    open_roles = jobs["company"].value_counts() if not jobs.empty else pd.Series(dtype=int)
    status = {}
    for app in apps.sort_values("last_update").itertuples():  # the latest application at a company wins
        status[app.company] = app.status
    rows = []
    for company in dict.fromkeys([*status, *open_roles.index]):  # the tracker's companies first, no repeats
        works, about = net.at(company)
        if works or about:
            app_status = status.get(company, "")
            rank = (0 if app_status in (*ACTIVE, "Offer") else 1 if app_status else 2, -int(open_roles.get(company, 0)))
            rows.append((rank, company, works, about, int(open_roles.get(company, 0)), app_status))
    rows.sort(key=lambda row: row[0])
    cards = "".join(firm_card(company, works, about, roles, app_status, i)
                    for i, (_, company, works, about, roles, app_status) in enumerate(rows[:12]))
    return f'<div class="sch-firms">{cards}</div>' if cards else ""


def who_you_know(contacts: pd.DataFrame, net: Network, jobs: pd.DataFrame, apps: pd.DataFrame, roles: dict,
                 applied: dict, steps: dict):
    grid = firms(net, jobs, apps)
    if grid:
        st.html(label("Where you know someone", "domain", "Companies in your tracker first, then the ones with the "
                      "most MBA roles open. Hover a name on a job card to see who it is.") + grid)
    st.html(label("Everyone", "group", "Pick a row to add them to your coffee chats or to draft a note."))
    cols = st.columns([1.6, 2.4])
    query = cols[0].text_input("Search", placeholder="Search names, companies or titles", label_visibility="collapsed")
    view = cols[1].segmented_control("Show", VIEWS, default=VIEWS[0], label_visibility="collapsed") or VIEWS[0]
    table = contacts.assign(open_roles=[roles.get(c, 0) for c in contacts["id"]],
                            application=[applied.get(c, ("",))[0] for c in contacts["id"]],
                            board=contacts["stage"].replace("", "–"),
                            connected=pd.to_datetime(contacts["connected_on"], errors="coerce"),
                            how=contacts["source"].map(SOURCES).fillna(""))
    if query:
        text = (table["name"] + " " + table["company"] + " " + table["title"]).str.lower()
        for word in query.lower().split():
            keep = text.str.contains(word, regex=False)
            table, text = table[keep], text[keep]
    table = {"At companies hiring": table[table["open_roles"] > 0],
             "Where I've applied": table[table["application"] != ""],
             "On the board": table[table["stage"] != ""]}.get(view, table)
    table = table.sort_values(["open_roles", "name"], ascending=[False, True]).reset_index(drop=True)
    if table.empty:
        st.info("No one matches. Try another search or view.")
        return
    event = st.dataframe(
        table[["name", "title", "company", "board", "application", "open_roles", "relationship", "connected", "how"]],
        hide_index=True, width="stretch", height=380, on_select="rerun", selection_mode="single-row",
        key="network_table", column_config={
            "name": st.column_config.TextColumn("Name", width=150),
            "title": st.column_config.TextColumn("Title", width=230),
            "company": st.column_config.TextColumn("Company", width=140),
            "board": st.column_config.TextColumn("Coffee chat", width=100),
            "application": st.column_config.TextColumn("Your application", width=120),
            "open_roles": st.column_config.NumberColumn("Open MBA roles", width=110,
                                                        help="MBA-track roles open at their company in the jobs feed"),
            "relationship": st.column_config.TextColumn("Relationship", width=120),
            "connected": st.column_config.DateColumn("Connected", format="MMM YYYY", width=100),
            "how": st.column_config.TextColumn("From", width=120)})
    rows = event.selection.rows if event and event.selection else []
    if not rows or rows[0] >= len(table):
        return
    person = table.iloc[rows[0]].to_dict()
    contact_id = int(person["id"])
    cols = st.columns([2.2, 1, 1, 1], vertical_alignment="center")
    cols[0].markdown(f"**{esc(person['name'])}** · {esc(role_line(person))}")
    if person["stage"]:
        cols[1].button(f"On the board: {person['stage']}", disabled=True, width="stretch", key="net-on-board")
    elif cols[1].button("Add to coffee chats", icon=":material/person_add:", width="stretch", key="net-add"):
        tracker().set_contact_stage(workspace(), contact_id, "To reach out",
                                    datetime.now(timezone.utc).replace(microsecond=0).isoformat())
        st.toast(f"Added {person['name']} to your coffee chats", icon=":material/person_add:")
        st.rerun()
    cols[2].button("Open contact", icon=":material/contact_page:", width="stretch", key="net-open",
                   on_click=open_contact, args=(contact_id,), help="Shows them under Contact, above")
    days = (pd.Timestamp.now(tz="UTC") - person["last_touch"]).days if pd.notna(person["last_touch"]) else None
    button, request = draft_request(person, days,
                                    is_due(steps, contact_id) and person["stage"] in ("Chatted", "Referred"))
    if cols[3].button(button, icon=":material/edit_note:", type="primary", width="stretch", key="net-draft"):
        ask_copilot(request)


# ---------------------------------------------------------------- importing from LinkedIn, adding by hand

def import_panel(contacts: pd.DataFrame):
    store, ws = tracker(), workspace()
    sample = bool((contacts["source"] == "sample").any())
    left, right = st.columns([1.1, 1], gap="large")
    with left:
        st.html(label("Bring in your LinkedIn connections", "download",
                      "LinkedIn doesn't let other apps read your connections, but it lets you download them.")
                + '<ol class="sch-steps"><li>On LinkedIn, click <b>Me</b> → <b>Settings &amp; Privacy</b> → '
                  '<b>Data privacy</b> → <b>Get a copy of your data</b>.</li>'
                  '<li>Pick <b>Want something in particular?</b>, tick <b>Connections</b>, and click '
                  '<b>Request archive</b>.</li>'
                  '<li>LinkedIn emails you a link, usually within minutes. Download the ZIP and drop it here '
                  '(or just the <b>Connections.csv</b> inside it).</li></ol>')
        st.caption("Only Connections.csv is read, even from LinkedIn's full archive. Names, companies, titles, profile "
                   "links and connection dates are kept with your tracker; email addresses in the file aren't. "
                   "Run it again any time to add new connections: people already here keep their history.")
    with right:
        upload = st.file_uploader("LinkedIn export", type=["zip", "csv"], label_visibility="collapsed",
                                  key=f"linkedin-{st.session_state.get('imports', 0)}",  # a new key empties it
                                  help="The ZIP LinkedIn sends, or the Connections.csv inside it")
        if sample:
            st.caption("Importing your own connections replaces Jordan's sample ones.")
        if st.button("Import connections", icon=":material/upload:", type="primary", disabled=upload is None):
            try:
                people = read_linkedin_export(upload.getvalue())
            except ValueError as err:
                st.error(str(err))
            else:
                if sample:
                    store.delete_contacts(ws, "sample")
                added, updated = store.import_contacts(ws, people, source="linkedin")
                st.session_state.imports = st.session_state.get("imports", 0) + 1
                st.toast(f"Imported {added:,} new connection{'s' if added != 1 else ''}"
                         + (f", updated {updated:,}" if updated else ""), icon=":material/group_add:")
                st.rerun()

    with st.expander("Add someone by hand", icon=":material/person_add:"):
        with st.form("add_contact", clear_on_submit=True, border=False):
            cols = st.columns(2)
            name = cols[0].text_input("Name", placeholder="Taylor Brooks")
            company = cols[1].text_input("Company", placeholder="Amazon")
            title = cols[0].text_input("Title", placeholder="Senior Product Manager")
            link = cols[1].text_input("LinkedIn profile link (optional)",
                                      placeholder="https://www.linkedin.com/in/…")
            cols = st.columns(2)
            relationship = cols[0].text_input("Relationship (optional)", placeholder="Simon alum")
            stage = cols[1].selectbox("Put them on the board", NETWORK_STAGES + [OFF_BOARD])
            if st.form_submit_button("Add contact", icon=":material/add:"):
                if not name.strip() or not company.strip():
                    st.warning("Enter a name and a company.")
                else:
                    store.add_contact(ws, name, company, title=title, relationship=relationship,
                                      profile_url=profile_url(link), stage="" if stage == OFF_BOARD else stage)
                    st.toast(f"Added {name.strip()}", icon=":material/person_add:")
                    st.rerun()

    if not contacts.empty:
        with st.popover(f"Delete all {len(contacts):,} contacts", icon=":material/delete:"):
            st.markdown("This removes every contact and their history from this app. Your LinkedIn account and your "
                        "inbox aren't touched.")
            if st.button("Delete them", icon=":material/delete_forever:", type="primary"):
                store.delete_contacts(ws)
                st.rerun()


def how_it_works():
    st.html(label("How the networking tracker works", "account_tree",
                  "Your network, kept current by the same AI that reads your inbox"))
    left, right = st.columns(2, gap="large")
    left.markdown(
        "- **Your connections** come from LinkedIn's own export. LinkedIn doesn't let apps read your connections "
        "directly: its Connections API is open only to approved partners, and its data-portability API only to "
        "members in the EU, EEA and Switzerland. The export works for everyone.\n"
        "- **Job cards** say *You know 2 people at Stripe*: names are matched by company, so *Amazon Web Services* "
        "counts as Amazon, but *Metabase* doesn't count as Meta. Hover the line to see who.\n"
        "- **The AI email router** has a networking route: a recruiter's outreach, an alum's reply or a referral "
        "adds the person here, or moves them along. Recruiters who sign your application emails are added too.")
    right.markdown(
        "- **The coffee-chat board** follows each conversation: *To reach out, Reached out, In touch, Chatted, "
        f"Referred*. Plain code, not the AI, moves people, and never backwards. After {FOLLOW_UP_DAYS} days "
        "without a reply, a follow-up is due; after a chat or a referral, a thank-you note.\n"
        "- **The Career Copilot's networking agent** drafts outreach, follow-ups, replies and thank-you notes from "
        "what's on record. You send them yourself: the app never messages anyone.")


# ---------------------------------------------------------------- page

def render():
    store, ws = tracker(), workspace()
    contacts = store.contacts(ws)
    if (contacts["source"] == "sample").any():
        status = ("Jordan's sample network", "amber", "science")
    else:
        status = (f"{len(contacts):,} contacts", "green", "")
    st.html(page_header("Networking", "MBA recruiting runs on coffee chats. See who you know at every company that's "
                        "hiring, keep each conversation moving, and let the Copilot draft the notes.", *status))
    if st.session_state.get("inbox_mode") == "demo" and not st.session_state.get("demo_synced"):
        with st.spinner("Reading Jordan's demo inbox with the AI email router…"):  # it logs recruiters and replies
            ensure_demo_synced()
    contacts, touches, apps = store.contacts(ws), store.touchpoints(ws), store.applications(ws)
    jobs = job_feed().jobs()
    net = Network(contacts)
    steps = next_steps(contacts, touches)
    roles, applied = company_facts(net, jobs, apps)
    st.html(network_stats(contacts, steps, roles, applied))

    st.subheader("Coffee chats", anchor=False)
    board(contacts, steps, applied)

    tabs = st.tabs([":material/contact_page: Contact", ":material/person_search: Who you know",
                    ":material/upload_file: Import from LinkedIn", ":material/account_tree: How it works"])
    with tabs[0]:
        if contacts.empty:
            st.info("No contacts yet. Import your LinkedIn connections, or add someone by hand.")
        else:
            contact_panel(contacts, touches, steps, applied)
    with tabs[1]:
        if contacts.empty:
            st.caption("Import your LinkedIn connections to see who you know at each company.")
        else:
            who_you_know(contacts, net, jobs, apps, roles, applied, steps)
    with tabs[2], st.container(border=True, key="card-import"):
        import_panel(contacts)
    with tabs[3], st.container(border=True, key="card-how-network"):
        how_it_works()
