"""📈 Jobs of the Week: the MBA job market from ~80 employers' job boards, ranked by MBA fit."""
import json

import altair as alt
import pandas as pd
import streamlit as st

from app_data import cached_jobs_brief, job_feed, tracker, workspace
from companies import EMPLOYERS
from copilot import market_stats
from feed import this_week
from jobs import FUNCTIONS, US_STATES, state_of
from sponsorship import LIKELY_TO_SPONSOR, RULED_OUT, rank
from ui import (FUNCTION_COLORS, ago, chip, esc, hero, short_location, show_chart, supported, visa_chip, visa_label,
                visa_words)

WINDOWS = {"7 days": 7, "14 days": 14, "30 days": 30}
LEVELS = ["MBA Internship", "Associate", "Manager", "Senior", "Director+"]
# Nested: "likely to sponsor" postings are all open to visa holders
VISA_FILTERS = ["Any sponsorship status", "Open to visa holders", "Likely to sponsor"]


@st.fragment(run_every="5s")
def feed_status():
    """'Live · updated 12 min ago', or a refresh in progress; reloads the page when fresh jobs arrive."""
    feed = job_feed()
    if feed.refreshing:
        st.session_state.feed_was_refreshing = True
        st.caption(":material/sync: Refreshing from the employers' job boards… the page updates when it's done.")
    elif st.session_state.pop("feed_was_refreshing", False):
        st.rerun()
    else:
        when = f"updated {ago(feed.fetched_at)}" if feed.fetched_at is not None else "not fetched yet"
        note = f" · {feed.error}" if feed.error else ""
        st.caption(f":material/cloud_done: Live from {len(EMPLOYERS)} employers' public job boards · {when}{note}")


def save_job(job: dict):
    tracker().save_job(workspace(), job)
    st.toast(f"Saved **{job['company']}** – {job['title']} to your tracker", icon="🔖")


def opened_job(job: dict):
    """Apply opens the posting in a new tab and saves the job; its confirmation email then moves it to Applied."""
    tracker().save_job(workspace(), job)
    st.toast(f"Opened **{job['company']}**'s posting · saved to your tracker until the confirmation email arrives",
             icon="🚀")


def job_card(job: pd.Series) -> str:
    chips = [chip(job["function"], "")]
    if job["mba_mentioned"]:
        chips.insert(0, chip("Asks for an MBA", "gold"))
    if job["level"] == "MBA Internship":
        chips.insert(0, chip("MBA internship", "violet"))
    if job["salary"]:
        chips.append(chip(job["salary"], "green"))
    quote, note = job.get("visa_quote") or "", job.get("visa_employer") or ""
    chips.append(visa_chip(job["visa"], job.get("visa_posting", ""), int(job["h1b_approvals"]), quote, note))
    says = f'<div class="says" title="{esc(quote)}">“{esc(quote)}”</div>' if quote else ""
    if note:  # the posting doesn't rule sponsorship in or out, but many of the employer's other postings do
        says += '<div class="says">' + esc(f"{note}." if quote else f"This posting doesn't say; {note}.") + "</div>"
    return (f'<div class="sch-card job"><div class="co">{esc(job["company"])} · {esc(job["industry"])}</div>'
            f'<div class="ti" title="{esc(job["title"])}">{esc(job["title"])}</div>'
            f'<div class="meta" title="{esc(job["location"])}">📍 {esc(short_location(job["location"]))} · '
            f'posted {ago(job["posted"])}</div><div>{"".join(chips)}</div>{says}</div>')


def job_buttons(job: pd.Series):
    left, right = st.columns(2)
    record = {k: job[k] for k in ("company", "title", "location", "url", "source")}
    left.link_button("Apply", job["url"], icon=":material/open_in_new:", width="stretch", type="primary",
                     **supported(st.link_button, on_click=opened_job, args=(record,), key=f"apply-{job['id']}"))
    right.button("Save", key=f"save-{job['id']}", icon=":material/bookmark_add:", width="stretch",
                 on_click=save_job, args=(record,))


def function_chart(frame: pd.DataFrame):
    counts = frame["function"].value_counts().reset_index()
    counts.columns = ["function", "jobs"]
    return (alt.Chart(counts).mark_bar(cornerRadiusEnd=4)
            .encode(x=alt.X("jobs:Q", title=None),
                    y=alt.Y("function:N", sort="-x", title=None, axis=alt.Axis(labelLimit=180, labelOverlap=False)),
                    color=alt.Color("function:N", scale=alt.Scale(domain=list(FUNCTION_COLORS),
                                                                  range=list(FUNCTION_COLORS.values())), legend=None),
                    tooltip=["function", "jobs"])
            .properties(height=300))


def company_chart(frame: pd.DataFrame):
    counts = (frame.groupby(["company"]).agg(jobs=("id", "count"), sponsors=("h1b_approvals", "first"))
              .sort_values("jobs", ascending=False).head(10).reset_index())
    counts["H-1B sponsor"] = counts["sponsors"].map(lambda n: "10+ H-1Bs in FY22" if n >= 10 else "Under 10")
    return (alt.Chart(counts).mark_bar(cornerRadiusEnd=4)
            .encode(x=alt.X("jobs:Q", title=None),
                    y=alt.Y("company:N", sort="-x", title=None, axis=alt.Axis(labelLimit=160, labelOverlap=False)),
                    color=alt.Color("H-1B sponsor:N", scale=alt.Scale(domain=["10+ H-1Bs in FY22", "Under 10"],
                                                                      range=["#1E40AF", "#A5B4D6"]),
                                    legend=alt.Legend(orient="bottom", title=None, labelLimit=140)),
                    tooltip=["company", "jobs", alt.Tooltip("sponsors:Q", title="H-1B approvals FY22")])
            .properties(height=300))


def daily_chart(frame: pd.DataFrame):
    days = frame.assign(day=frame["posted"].dt.tz_convert("America/New_York").dt.date).groupby("day").size()
    days = days.reset_index(name="jobs")
    days["day"] = pd.to_datetime(days["day"])
    return (alt.Chart(days).mark_area(line={"color": "#1E40AF"}, color=alt.Gradient(
        gradient="linear", stops=[alt.GradientStop(color="#FFFFFF", offset=0), alt.GradientStop(color="#93A8E8", offset=1)],
        x1=1, x2=1, y1=1, y2=0))
            .encode(x=alt.X("day:T", title=None, axis=alt.Axis(format="%b %d")), y=alt.Y("jobs:Q", title=None),
                    tooltip=[alt.Tooltip("day:T", format="%a %b %d"), "jobs"])
            .properties(height=300))


def render():
    feed = job_feed()
    if feed.stale and not feed.refreshing:
        feed.refresh_in_background()
    jobs = feed.jobs()
    week = this_week(jobs, 7)

    st.html(hero("Jobs of the Week", "Top MBA jobs this week",
                 "MBA-track roles in product, strategy, consulting, finance and marketing, pulled live from the job "
                 "boards of ~80 employers and ranked by how well they fit an MBA. Each one is checked for sponsorship: "
                 "what the posting itself says about visas, and the employer's H-1B record.",
                 [("MBA roles posted this week", f"{len(week):,}"),
                  ("ask for an MBA", f"{int(week['mba_mentioned'].sum())}"),
                  ("likely to sponsor", f"{int(week['visa'].isin(LIKELY_TO_SPONSOR).sum())}"),
                  ("rule out sponsorship", f"{int(week['visa'].isin(RULED_OUT).sum())}"),
                  ("open roles in the feed", f"{len(jobs):,}")]))
    feed_status()

    if jobs.empty:
        st.warning("The job boards couldn't be reached and there's no saved snapshot yet. Try again in a minute.")
        return

    brief_slot = st.container()  # filled last, so the jobs show while the AI writes its brief
    listing(jobs, feed)
    with brief_slot:
        ai_brief(market_stats(week, 7, total_feed=len(jobs)))


def ai_brief(stats: dict):
    try:
        with st.spinner("Writing this week's AI brief…"):
            brief = cached_jobs_brief(json.dumps(stats, sort_keys=True, default=str))
        st.html('<div class="sch-brief"><h4>✨ AI brief · this week in MBA recruiting</h4></div>')
        st.markdown(brief.replace("$", r"\$"))
    except Exception as err:  # no API key or an API error: the dashboard still works
        st.caption(f"AI brief unavailable ({type(err).__name__}).")


def listing(jobs: pd.DataFrame, feed):
    """Filters, top picks, charts and the full table."""
    # ------------------------------------------------------------ filters
    with st.container(border=True):
        top = st.columns([2.2, 1.2, 1.1, 1.1])
        query = top[0].text_input("Search", placeholder="Search titles, companies or teams, e.g. pricing, Stripe",
                                  label_visibility="collapsed", **supported(st.text_input, icon=":material/search:"))
        states = sorted({s for s in jobs["location"].map(state_of) if s})
        place = top[1].selectbox("Location", ["Anywhere in the US", "Remote", *[f"{US_STATES[s]} ({s})" for s in states]],
                                 label_visibility="collapsed")
        window = top[2].segmented_control("Posted within", list(WINDOWS), default="7 days",
                                          label_visibility="collapsed") or "7 days"
        sort = top[3].selectbox("Sort", ["Best MBA fit", "Newest", "Best for visa holders"], label_visibility="collapsed")
        functions = st.pills("Function", sorted({name for name, _ in FUNCTIONS} | {"Other MBA role"},
                                                key=lambda n: list(FUNCTION_COLORS).index(n)),
                             selection_mode="multi", label_visibility="collapsed")
        more = st.columns([1.25, 1.05, 0.7, 1.3])
        visa_filter = more[0].selectbox("Sponsorship", VISA_FILTERS, label_visibility="collapsed")
        mba_only = more[1].toggle("Asks for an MBA", help="The posting mentions an MBA")
        pay_only = more[2].toggle("Pay listed")
        levels = more[3].multiselect("Level", LEVELS, placeholder="Any level", label_visibility="collapsed")

    view = this_week(jobs, WINDOWS[window])
    if query:
        text = (view["title"] + " " + view["company"] + " " + view["department"].fillna("")).str.lower()
        for word in query.lower().split():
            keep = text.str.contains(word, regex=False)
            view, text = view[keep], text[keep]
    if place == "Remote":
        view = view[view["remote"]]
    elif place != "Anywhere in the US":
        code = place[-3:-1]
        view = view[view["location"].map(state_of) == code]
    if functions:
        view = view[view["function"].isin(functions)]
    if visa_filter == "Open to visa holders":  # hides postings that rule sponsorship out
        view = view[~view["visa"].isin(RULED_OUT)]
    elif visa_filter == "Likely to sponsor":  # says it sponsors, or doesn't say at an employer with 10+ H-1Bs
        view = view[view["visa"].isin(LIKELY_TO_SPONSOR)]
    if mba_only:
        view = view[view["mba_mentioned"]]
    if pay_only:
        view = view[view["salary"] != ""]
    if levels:
        view = view[view["level"].isin(levels)]
    if sort == "Best for visa holders":  # says it sponsors, then likely ... ; postings that rule it out last
        view = (view.assign(visa_rank=view["visa"].map(rank))
                .sort_values(["visa_rank", "h1b_approvals", "score"], ascending=[True, False, False]))
    else:
        view = view.sort_values(["score", "posted"] if sort == "Best MBA fit" else ["posted", "score"], ascending=False)

    st.subheader(f"Top picks · {len(view):,} matching roles", anchor=False)
    if view.empty:
        st.info("No roles match these filters. Try a longer window or fewer filters.")
        return
    picks = view.head(6) if sort == "Newest" else view.drop_duplicates("company").head(6)
    for row_start in range(0, len(picks), 3):
        row = [job for _, job in picks.iloc[row_start:row_start + 3].iterrows()]
        # One grid per row keeps the cards the same height, so the buttons below them line up
        st.html(f'<div class="sch-grid">{"".join(job_card(job) for job in row)}</div>')
        for column, job in zip(st.columns(3), row):
            with column:
                job_buttons(job)

    st.subheader("The market at a glance", anchor=False)
    charts = st.columns(3)
    with charts[0]:
        st.caption("**Roles by function**")
        show_chart(function_chart(view))
    with charts[1]:
        st.caption("**Who's hiring most**")
        show_chart(company_chart(view))
    with charts[2]:
        st.caption("**Postings per day**")
        show_chart(daily_chart(view))

    st.subheader("All matching roles", anchor=False)
    table = view.assign(posted_on=view["posted"].dt.tz_convert("America/New_York").dt.strftime("%b %d"),
                        place=view["location"].map(short_location),
                        sponsorship=[visa_label(s, int(n)) for s, n in zip(view["visa"], view["h1b_approvals"])],
                        said=[visa_words(q, n) for q, n in zip(view["visa_quote"], view["visa_employer"])])
    st.dataframe(  # the columns people scan first come first, so nothing important scrolls out of view
        table[["title", "company", "url", "score", "sponsorship", "salary", "h1b_approvals", "posted_on", "function",
               "level", "place", "said"]],
        hide_index=True, height=420, width="stretch",
        column_config={
            "title": st.column_config.TextColumn("Role", width="large"),
            "company": st.column_config.TextColumn("Company", width="small"),
            "url": st.column_config.LinkColumn("Posting", display_text="Open ↗", width="small"),
            "score": st.column_config.ProgressColumn("MBA fit", min_value=0, max_value=10, format="%d/10",
                                                     width="small",
                                                     help="Asks for an MBA, core MBA function, post-MBA level, recency"),
            "sponsorship": st.column_config.TextColumn(
                "Sponsorship", width="medium",
                help="What the posting says about visas; if it says nothing, the employer's FY2022 H-1B approvals "
                     "(10+ likely, 1-9 possible)"),
            "salary": st.column_config.TextColumn("Pay", width="small"),
            "h1b_approvals": st.column_config.NumberColumn("H-1B FY22", help="H-1B approvals in FY2022 (USCIS)",
                                                           format="%d", width="small"),
            "posted_on": st.column_config.TextColumn("Posted", width="small"),
            "function": "Function", "level": "Level",
            "place": st.column_config.TextColumn("Location", width="medium"),
            "said": st.column_config.TextColumn("What the posting says about visas", width="large"),
        })
    with st.expander("How the feed works", icon=":material/info:"):
        st.markdown(
            f"- **Sources:** the public job-board APIs of {len(EMPLOYERS)} employers that hire MBAs (Greenhouse, "
            "Lever and Ashby) plus Amazon's job search, refreshed every 6 hours in the background. LinkedIn and "
            "Indeed don't offer public job APIs and forbid scraping; set `JSEARCH_API_KEY` to add their listings "
            "through JSearch (Google for Jobs).\n"
            "- **MBA-track filter:** job titles are classified into MBA functions (product, strategy & ops, "
            "consulting, finance, marketing ...); engineering, sales-development, support and hourly roles are "
            "left out, as are postings outside the US.\n"
            "- **MBA fit score (0–10):** +3 if the posting asks for an MBA, +2 for an MBA internship, +2 for a core "
            "MBA function, +2 for manager or associate level (+1 senior, −1 director and above), +1 if posted in the "
            "last 3 days.\n"
            "- **Sponsorship check:** rules find the sentences where a posting talks about visas, work authorization, "
            "citizenship or security clearances (usually near the end, so this runs on the full posting), and an AI "
            "model reads them: does it sponsor, rule sponsorship out, take OPT only, or require U.S. citizenship or "
            "a clearance? The sentence it relied on is shown. A posting's own \"no\" overrides the employer's record; "
            "a posting that doesn't say is rated by the employer's FY2022 H-1B approvals from USCIS (10+ likely, "
            "1–9 possible; see the International Hub), and if other postings from the same employer rule "
            "sponsorship out, the card says how many. If the AI is unavailable, the rules decide.\n"
            "- **Apply** opens the posting and saves it to your tracker; its confirmation email then moves it to "
            "Applied automatically.")
        if feed.status:
            failed = {name: note for name, note in feed.status.items() if note.startswith("failed")}
            st.caption(f"Last refresh: {len(feed.status) - len(failed)} of {len(feed.status)} sources responded."
                       + (f" Failed: {', '.join(failed)}." if failed else ""))
