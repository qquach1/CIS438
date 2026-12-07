"""📈 Jobs of the Week: the MBA job market from ~80 employers' job boards, ranked by MBA fit."""
import json

import altair as alt
import pandas as pd
import streamlit as st

from app_data import cached_jobs_brief, job_feed, network, tracker, workspace
from companies import EMPLOYERS
from copilot import market_stats
from feed import this_week
from jobs import FUNCTIONS, US_STATES, state_of
from network import Network, known_chip_text
from sponsorship import LIKELY_TO_SPONSOR, RULED_OUT, rank
from ui import (FUNCTION_ORDER, ago, brief_header, chip, esc, hero_card, icon, initials, known_chip, kpis, label,
                page_header, short_location, show_chart, supported, tone_for, visa_chip, visa_label, visa_words)

TITLE = "Jobs of the Week"
SUBTITLE = "MBA-track roles from ~80 employers' job boards, ranked by MBA fit and checked for visa sponsorship."
WINDOWS = {"7 days": 7, "14 days": 14, "30 days": 30}
SPONSOR_KINDS = ["10+ H-1Bs in FY22", "Under 10"]
LEVELS = ["MBA Internship", "Associate", "Manager", "Senior", "Director+"]
# Nested: "likely to sponsor" postings are all open to visa holders
VISA_FILTERS = ["Any sponsorship status", "Open to visa holders", "Likely to sponsor"]


@st.fragment(run_every="5s")
def feed_status():
    """The page header, with the feed's state: 'Live · updated 12 min ago', or a refresh in progress. Reloads the
    page when fresh jobs arrive."""
    feed = job_feed()
    if feed.refreshing:
        st.session_state.feed_was_refreshing = True
        st.html(page_header(TITLE, SUBTITLE, "Refreshing from the job boards…", "amber", "sync"))
    elif st.session_state.pop("feed_was_refreshing", False):
        st.rerun()
    else:
        when = f"updated {ago(feed.fetched_at)}" if feed.fetched_at is not None else "not fetched yet"
        st.html(page_header(TITLE, SUBTITLE, f"Live · {when}"))
        if feed.error:
            st.caption(f":material/error: {feed.error}")


def save_job(job: dict):
    tracker().save_job(workspace(), job)
    st.toast(f"Saved **{job['company']}** – {job['title']} to your tracker", icon=":material/bookmark_added:")


def opened_job(job: dict):
    """Apply opens the posting in a new tab and saves the job; its confirmation email then moves it to Applied."""
    tracker().save_job(workspace(), job)
    st.toast(f"Opened **{job['company']}**'s posting · saved to your tracker until the confirmation email arrives",
             icon=":material/open_in_new:")


def job_card(job: pd.Series, order: int = 0, people: Network | None = None) -> str:
    chips = [chip(job["function"], "")]
    if job["mba_mentioned"]:
        chips.insert(0, chip("Asks for an MBA", "gold"))
    if job["level"] == "MBA Internship":
        chips.insert(0, chip("MBA internship", "violet"))
    if job["salary"]:
        chips.append(chip(job["salary"], "green"))
    quote, note = job.get("visa_quote") or "", job.get("visa_employer") or ""
    chips.append(visa_chip(job["visa"], job.get("visa_posting", ""), int(job["h1b_approvals"]), quote, note))
    words = f"<i>“{esc(quote)}”</i>" if quote else ""
    if note:  # the posting doesn't rule sponsorship in or out, but many of the employer's other postings do
        words += (" " if quote else "") + esc(f"{note}." if quote else f"This posting doesn't say; {note}.")
    says = f'<div class="says" title="{esc(quote or note)}">{words}</div>' if words else ""
    company = job["company"]
    if people is not None:  # "You know 2 people at Stripe", first: the one line that's about the student
        chips.insert(0, known_chip(*known_chip_text(company, *people.at(company))))
    return (f'<div class="sch-job" style="--i:{order}"><div class="head">'
            f'<div class="logo t-{tone_for(company)}" aria-hidden="true">{esc(initials(company))}</div>'
            f'<div><div class="co">{esc(company)}</div><div class="ind">{esc(job["industry"])}</div></div>'
            f'<span class="fit" title="MBA fit score, out of 10">{int(job["score"])}/10 fit</span></div>'
            f'<div class="ti" title="{esc(job["title"])}">{esc(job["title"])}</div>'
            f'<div class="meta"><span title="{esc(job["location"])}">{icon("location_on")}'
            f'{esc(short_location(job["location"]))}</span><span>{icon("schedule")}{ago(job["posted"])}</span></div>'
            f'<div>{"".join(chips)}</div>{says}</div>')


def job_buttons(job: pd.Series):
    left, right = st.columns(2)
    record = {k: job[k] for k in ("company", "title", "location", "url", "source")}
    left.link_button("Apply", job["url"], icon=":material/open_in_new:", width="stretch", type="primary",
                     **supported(st.link_button, on_click=opened_job, args=(record,), key=f"apply-{job['id']}"))
    right.button("Save", key=f"save-{job['id']}", icon=":material/bookmark_add:", width="stretch",
                 on_click=save_job, args=(record,))


# The charts set no colors of their own: marks take the theme's chart colors, so they suit light and dark.
def ranked_bars(counts: pd.DataFrame, name: str, title: str, color=None, extra_tooltips=()):
    """Horizontal bars, longest first, with each count at the end of its bar instead of an x axis."""
    order = counts.sort_values("jobs", ascending=False)[name].tolist()  # sort="-x" is dropped when layers differ
    base = alt.Chart(counts).encode(
        y=alt.Y(f"{name}:N", sort=order, title=None,
                axis=alt.Axis(labelLimit=180, labelOverlap=False, ticks=False, domain=False, labelPadding=6)),
        x=alt.X("jobs:Q", title=None, axis=None, scale=alt.Scale(domain=[0, int(counts["jobs"].max() * 1.15) + 1])),
        tooltip=[alt.Tooltip(f"{name}:N", title=title), alt.Tooltip("jobs:Q", title="Roles"), *extra_tooltips])
    bars = base.mark_bar(cornerRadiusEnd=4)
    if color is not None:
        bars = bars.encode(color=color)
    # ui.CSS recolors chart text for the theme; this gray is the fallback, readable on light and dark
    labels = base.mark_text(align="left", dx=5, fontSize=12, color="#808495").encode(text="jobs:Q")
    return (bars + labels).properties(height=300)


def function_chart(frame: pd.DataFrame):
    counts = frame["function"].value_counts().reset_index()
    counts.columns = ["function", "jobs"]
    return ranked_bars(counts, "function", "Function")


def company_chart(frame: pd.DataFrame):
    counts = (frame.groupby(["company"]).agg(jobs=("id", "count"), sponsors=("h1b_approvals", "first"))
              .sort_values("jobs", ascending=False).head(10).reset_index())
    counts["H-1B sponsor"] = counts["sponsors"].map(lambda n: SPONSOR_KINDS[0] if n >= 10 else SPONSOR_KINDS[1])
    color = alt.Color("H-1B sponsor:N", scale=alt.Scale(domain=SPONSOR_KINDS),
                      legend=alt.Legend(orient="bottom", title=None, labelLimit=140))
    return ranked_bars(counts, "company", "Company", color, [alt.Tooltip("sponsors:Q", title="H-1B approvals FY22")])


def daily_chart(frame: pd.DataFrame):
    days = frame.assign(day=frame["posted"].dt.tz_convert("America/New_York").dt.date).groupby("day").size()
    days = days.reset_index(name="jobs")
    days["day"] = pd.to_datetime(days["day"])
    hover = alt.selection_point(fields=["day"], nearest=True, on="mouseover", clear="mouseout", empty=False)
    base = alt.Chart(days).encode(x=alt.X("day:T", title=None, axis=alt.Axis(format="%b %d", grid=False)),
                                  y=alt.Y("jobs:Q", title=None))
    return (base.mark_area(opacity=.16, interpolate="monotone")
            + base.mark_line(strokeWidth=2, interpolate="monotone")
            + base.mark_point(filled=True, size=70)
            .encode(opacity=alt.condition(hover, alt.value(1), alt.value(0)),
                    tooltip=[alt.Tooltip("day:T", title="Day", format="%a %b %d"),
                             alt.Tooltip("jobs:Q", title="Roles posted")])
            .add_params(hover)).properties(height=300)


def render():
    feed = job_feed()
    if feed.stale and not feed.refreshing:
        feed.refresh_in_background()
    jobs = feed.jobs()
    week = this_week(jobs, 7)
    feed_status()

    if jobs.empty:
        st.warning("The job boards couldn't be reached and there's no saved snapshot yet. Try again in a minute.")
        return

    hiring = week["company"].value_counts()
    top = hiring.index[:5].tolist()
    today = pd.Timestamp.now(tz="America/New_York")
    start = today - pd.Timedelta(days=6)
    st.html(hero_card("Weekly snapshot", f"{len(week):,}", "MBA roles posted this week",
                      [("domain", f"{hiring.size} employers hiring"),
                       ("calendar_today", f"{start:%b} {start.day} – {today:%b} {today.day}")],
                      people=top, more=max(hiring.size - len(top), 0),
                      caption=("Most active: " + ", ".join(top[:3])) if top else ""))
    st.html(kpis([
        ("school", "amber", f"{int(week['mba_mentioned'].sum())}", "Ask for an MBA", "say so in the posting"),
        ("verified", "green", f"{int(week['visa'].isin(LIKELY_TO_SPONSOR).sum())}", "Likely to sponsor",
         "say so, or the employer had 10+ H-1Bs"),
        ("block", "red", f"{int(week['visa'].isin(RULED_OUT).sum())}", "Rule out sponsorship",
         "or need citizenship or a clearance"),
        ("work", "blue", f"{len(jobs):,}", "Open roles in the feed", f"from {len(EMPLOYERS)} employers' job boards")]))

    brief_slot = st.container()  # filled last, so the jobs show while the AI writes its brief
    listing(jobs, feed, network())
    with brief_slot:
        ai_brief(market_stats(week, 7, total_feed=len(jobs)))


def ai_brief(stats: dict):
    try:
        with st.spinner("Writing this week's AI brief…"):
            brief = cached_jobs_brief(json.dumps(stats, sort_keys=True, default=str))
        with st.container(key="brief_jobs"):
            st.html(brief_header("This week in MBA recruiting"))
            st.markdown(brief.replace("$", r"\$"))
    except Exception as err:  # no API key or an API error: the dashboard still works
        st.caption(f"AI brief unavailable ({type(err).__name__}).")


def listing(jobs: pd.DataFrame, feed, people: Network):
    """Filters, top picks, charts and the full table."""
    # ------------------------------------------------------------ filters
    with st.container(border=True, key="card-filters"):
        top = st.columns([2.1, 1.2, 1.4, 1.1])
        query = top[0].text_input("Search", placeholder="Search titles, companies or teams, e.g. pricing, Stripe",
                                  label_visibility="collapsed", **supported(st.text_input, icon=":material/search:"))
        states = sorted({s for s in jobs["location"].map(state_of) if s})
        place = top[1].selectbox("Location", ["Anywhere in the US", "Remote", *[f"{US_STATES[s]} ({s})" for s in states]],
                                 label_visibility="collapsed")
        window = top[2].segmented_control("Posted within", list(WINDOWS), default="7 days",
                                          label_visibility="collapsed") or "7 days"
        sort = top[3].selectbox("Sort", ["Best MBA fit", "Newest", "Best for visa holders"], label_visibility="collapsed")
        functions = st.pills("Function", sorted({name for name, _ in FUNCTIONS} | {"Other MBA role"},
                                                key=FUNCTION_ORDER.index),
                             selection_mode="multi", label_visibility="collapsed")
        more = st.columns([1.25, 1.05, 0.7, 1.05, 1.3])
        visa_filter = more[0].selectbox("Sponsorship", VISA_FILTERS, label_visibility="collapsed")
        mba_only = more[1].toggle("Asks for an MBA", help="The posting mentions an MBA")
        pay_only = more[2].toggle("Pay listed")
        known_only = more[3].toggle("I know someone", disabled=not len(people),
                                    help="Only companies where someone in your network works (Networking page)")
        levels = more[4].multiselect("Level", LEVELS, placeholder="Any level", label_visibility="collapsed")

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
    known = {company: people.count(company) for company in view["company"].unique()}
    view = view.assign(known=view["company"].map(known).fillna(0).astype(int))
    if known_only:
        view = view[view["known"] > 0]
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
    with st.container(key="rowpicks"):  # one card per job; each row's cards share a height (ui.CSS)
        for row_start in range(0, len(picks), 3):
            row = [job for _, job in picks.iloc[row_start:row_start + 3].iterrows()]
            for i, (column, job) in enumerate(zip(st.columns(3), row)):
                with column, st.container(border=True, key=f"pick-{job['id']}"):
                    st.html(job_card(job, row_start + i, people))
                    job_buttons(job)

    st.subheader("The market at a glance", anchor=False)
    charts = [("chart-function", "Roles by function", "category", "Matching roles in each MBA function",
               function_chart),
              ("chart-company", "Who's hiring most", "domain", "The 10 employers with the most matching roles",
               company_chart),
              ("chart-daily", "Roles posted per day", "show_chart", "When the matching roles went up", daily_chart)]
    with st.container(key="rowcharts"):
        for column, (key, title, mark, sub, make) in zip(st.columns(3), charts):
            with column, st.container(border=True, key=f"card-{key}"):
                st.html(label(title, mark, sub))
                show_chart(make(view))

    table = view.assign(posted_on=view["posted"].dt.tz_convert("America/New_York").dt.strftime("%b %d"),
                        place=view["location"].map(short_location),
                        sponsorship=[visa_label(s, int(n)) for s, n in zip(view["visa"], view["h1b_approvals"])],
                        said=[visa_words(q, n) for q, n in zip(view["visa_quote"], view["visa_employer"])],
                        known=view["known"].where(view["known"] > 0))  # blank, not 0, where you know no one
    st.subheader("All matching roles", anchor=False)
    with st.container(border=True, key="card-table"):
        st.html(label(f"{len(view):,} roles", "table_rows", "Click a column to sort; Open ↗ goes to the posting."))
        roles_table(table)
    with st.expander("How the feed works", icon=":material/info:"):
        how_the_feed_works(feed)


def roles_table(table: pd.DataFrame):
    st.dataframe(  # the columns people scan first come first, so nothing important scrolls out of view
        table[["title", "company", "url", "score", "known", "sponsorship", "salary", "h1b_approvals", "posted_on",
               "function", "level", "place", "said"]],
        hide_index=True, height=420, width="stretch",
        column_config={
            "title": st.column_config.TextColumn("Role", width=300),
            "company": st.column_config.TextColumn("Company", width=112),
            "url": st.column_config.LinkColumn("Posting", display_text="Open ↗", width=70),
            "known": st.column_config.NumberColumn("You know", format="%d", width=74,
                                                  help="People in your network at this company"),
            "score": st.column_config.ProgressColumn("MBA fit", min_value=0, max_value=10, format="%d/10",
                                                     width=92,
                                                     help="Asks for an MBA, core MBA function, post-MBA level, recency"),
            "sponsorship": st.column_config.TextColumn(
                "Sponsorship", width=190,
                help="What the posting says about visas; if it says nothing, the employer's FY2022 H-1B approvals "
                     "(10+ likely, 1-9 possible)"),
            "salary": st.column_config.TextColumn("Pay", width=116),
            "h1b_approvals": st.column_config.NumberColumn("H-1B FY22", help="H-1B approvals in FY2022 (USCIS)",
                                                           format="%d", width=80),
            "posted_on": st.column_config.TextColumn("Posted", width=80),
            "function": "Function", "level": "Level",
            "place": st.column_config.TextColumn("Location", width="medium"),
            "said": st.column_config.TextColumn("What the posting says about visas", width="large"),
        })


def how_the_feed_works(feed):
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
        "Applied automatically.\n"
        "- **You know 2 people at …** comes from your network on the **Networking** page: your LinkedIn "
        "connections and the people the inbox brought in, matched to each company by name. Hover it to see who.")
    if feed.status:
        failed = {name: note for name, note in feed.status.items() if note.startswith("failed")}
        st.caption(f"Last refresh: {len(feed.status) - len(failed)} of {len(feed.status)} sources responded."
                   + (f" Failed: {', '.join(failed)}." if failed else ""))
