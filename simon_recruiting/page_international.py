"""🌎 International Hub: what's changing for F-1 students, who sponsors H-1Bs, and sponsor-friendly jobs."""
import re
from datetime import date

import altair as alt
import pandas as pd
import streamlit as st

import h1b
from app_data import ai_visa_brief, federal_register, job_feed, visa_news
from feed import this_week
from news import TOPICS
from sponsorship import LIKELY_TO_SPONSOR, RULED_OUT, rank
from ui import (ago, brief_header, callout, chip, esc, kpis, label, page_header, short_location, show_chart, visa_label,
                visa_words)

TIER_RANGES = {"Frequent sponsor": "100+", "Regular sponsor": "10-99", "Occasional sponsor": "1-9"}
YEAR_AXIS = alt.Axis(labelAngle=0)
RULE_TONES = {"Proposed Rule": "gold", "Rule": "red", "Presidential Document": "violet", "Notice": "gray"}
MBA_INDUSTRIES = ["Professional & Technical Services", "Finance & Insurance", "Tech, Media & Telecom",
                  "Manufacturing", "Retail", "Healthcare", "Transportation & Logistics"]

BASICS = [
    ("CPT", "Curricular Practical Training",
     "Work that's part of your curriculum, such as a for-credit summer internship.",
     "Your school's DSO authorizes it on your I-20, before you start. Usually after one academic year.",
     "12 months or more of full-time CPT uses up your OPT eligibility."),
    ("OPT", "Optional Practical Training",
     "Up to 12 months of work in your field per degree level, usually after graduation.",
     "Apply to USCIS (Form I-765) with your DSO's recommendation, from 90 days before to 60 days after your "
     "program end date.",
     "Up to 90 days of unemployment allowed."),
    ("STEM OPT", "24-month STEM extension",
     "24 more months of OPT if your degree is on DHS's STEM list.",
     "Your employer must use E-Verify, and you both sign a Form I-983 training plan. Apply before your OPT ends.",
     "Up to 150 days of unemployment across OPT and STEM OPT."),
    ("H-1B", "Specialty occupation visa",
     "Employer-sponsored work visa for roles needing a specific bachelor's degree or higher.",
     "Most new hires go through the annual cap lottery: employers register in March, and approved H-1Bs start "
     "October 1. Since a December 2025 rule, the lottery favors higher-paid roles; a US master's degree still "
     "gets an extra chance.",
     "Cap-gap: if your employer files while your OPT is valid, your status can carry over to the H-1B start."),
]
OFFICIAL_LINKS = [
    ("USCIS · OPT for F-1 students",
     "https://www.uscis.gov/working-in-the-united-states/students-and-exchange-visitors/optional-practical-training-opt-for-f-1-students"),
    ("USCIS · STEM OPT extension",
     "https://www.uscis.gov/working-in-the-united-states/students-and-exchange-visitors/optional-practical-training-extension-for-stem-students-stem-opt"),
    ("Study in the States · Working in the US", "https://studyinthestates.dhs.gov/students/work/working-in-the-united-states"),
    ("Study in the States · STEM OPT hub", "https://studyinthestates.dhs.gov/stem-opt-hub"),
    ("USCIS · H-1B specialty occupations", "https://www.uscis.gov/working-in-the-united-states/h-1b-specialty-occupations"),
    ("USCIS · H-1B registration process",
     "https://www.uscis.gov/working-in-the-united-states/temporary-workers/h-1b-specialty-occupations/h-1b-electronic-registration-process"),
    ("USCIS · H-1B Employer Data Hub", "https://www.uscis.gov/tools/reports-and-studies/h-1b-employer-data-hub"),
    ("University of Rochester · International Services Office", "https://iso.rochester.edu/"),
]


def comments_note(rule: dict) -> str:
    closes = rule.get("comments_close")
    if not closes:
        return ""
    day = date.fromisoformat(closes)
    if day >= date.today():
        return chip(f"Comments open until {day:%b} {day.day}", "gold")
    return chip(f"Comments closed {day:%b} {day.day}", "gray")


def visa_ai_brief(rules: list[dict], headlines: list[dict]):
    try:
        with st.spinner("Summarizing the latest rules and headlines…"):
            brief, sources = ai_visa_brief(rules, headlines)
        with st.container(key="brief_visa"):
            st.html(brief_header("What changed recently for international students"))
            st.markdown(brief.replace("$", r"\$"))
            with st.expander("Sources for this brief", icon=":material/format_list_numbered:"):
                st.markdown("\n".join(f"{i}. [{s['title']}]({s['url']}) · {s['label']}"
                                      for i, s in enumerate(sources, 1)).replace("$", r"\$"))
    except Exception as err:  # no API key or an API error: the rest of the page still works
        st.caption(f"AI brief unavailable ({type(err).__name__}).")


def whats_changing(rules: list[dict], headlines: list[dict]):
    """The official rules and the news. Returns the empty spot at the top where the AI brief goes."""
    brief_slot = st.container()
    left, right = st.container(key="rowchanging").columns([1, 1.15], gap="medium")
    with left, st.container(border=True, key="card-rules"):
        st.html(label("Official rules and notices", "gavel",
                      "Federal Register documents from the past year on student work authorization and H-1Bs"))
        if not rules:
            st.info("The Federal Register didn't respond. Try again shortly.")
        st.html('<div class="sch-scroll">' + "".join(
            f'<div class="sch-rule" style="--i:{i}">{chip(rule["type"], RULE_TONES.get(rule["type"], "gray"))}'
            f'{comments_note(rule)}<div style="margin-top:.35rem"><a href="{esc(rule["url"])}" '
            f'target="_blank">{esc(rule["title"])}</a></div><div class="meta">{esc(rule["date"])} · '
            f'{esc(", ".join(rule["agencies"][:2]))}</div></div>' for i, rule in enumerate(rules)) + "</div>")
    with right, st.container(border=True, key="card-news"):
        news_card(headlines)
    return brief_slot


# The cards with their own inputs are fragments: changing an input redraws only that card, not the whole page.

@st.fragment
def news_card(headlines: list[dict]):
    st.html(label("In the news", "newspaper", "Headlines from the past 30 days, via Google News"))
    topics = st.pills("Topics", list(TOPICS), selection_mode="multi", label_visibility="collapsed",
                      key="news_topics")
    shown = [h for h in headlines if not topics or set(topics) & set(h["topics"])]
    st.caption(f"{len(shown)} headlines" + (" on these topics." if topics else "."))
    items = "".join(
        f'<div class="sch-news"><a href="{esc(h["link"])}" target="_blank">{esc(h["title"])}</a>'
        f'<div class="meta">{esc(h["source"])} · {ago(h["published"])} · {" · ".join(map(esc, h["topics"]))}'
        f'</div></div>' for h in shown[:25])
    st.html(f'<div class="sch-scroll">{items}</div>')


@st.fragment
def sponsor_lookup():
    st.html(label("Look up an employer", "search", "Its H-1B approvals by fiscal year, from USCIS"))
    name = st.text_input("Employer", value="DoorDash", placeholder="e.g. McKinsey, Amazon, Wegmans",
                         label_visibility="collapsed")
    if not name.strip():
        return
    profile = h1b.sponsor_profile(name.strip())
    if not profile["found"]:
        st.info(profile["note"])
        return
    table = h1b.history(h1b.find_keys(name.strip()))
    total = profile["total_approvals_latest"]
    tier = h1b.sponsor_tier(total)
    st.html(chip(tier, "green" if total >= 10 else "gray")
            + f'<span class="sch-note">{TIER_RANGES.get(tier, "No")} H-1B approvals in FY{h1b.LATEST_YEAR}</span>')
    short_year = str(h1b.LATEST_YEAR)[2:]
    columns = st.columns(3)
    columns[0].metric(f"New in FY{short_year}", f"{profile['initial_approvals_latest']:,}",
                      help="Initial approvals: new H-1B petitions, such as hires coming off OPT")
    columns[1].metric(f"All in FY{short_year}", f"{total:,}",
                      help="Initial approvals plus continuing ones (extensions for current employees)")
    rate = profile["initial_approval_rate_latest"]
    columns[2].metric("Approval rate", "–" if rate is None else f"{rate:.0%}",
                      help=f"Share of this employer's new H-1B petitions USCIS approved in FY{h1b.LATEST_YEAR}")
    long = table[["fiscal_year", "initial_approvals", "continuing_approvals"]].melt(
        id_vars="fiscal_year", var_name="kind", value_name="approvals")
    long["kind"] = long["kind"].map({"initial_approvals": "Initial (new hires)",
                                     "continuing_approvals": "Continuing (extensions)"})
    long["year"] = "FY" + long["fiscal_year"].astype(str)
    show_chart(alt.Chart(long).mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)  # theme colors
               .encode(x=alt.X("year:N", title=None, axis=YEAR_AXIS),
                       y=alt.Y("approvals:Q", title="H-1B approvals"),
                       color=alt.Color("kind:N", legend=alt.Legend(orient="bottom", title=None),
                                       scale=alt.Scale(domain=["Initial (new hires)", "Continuing (extensions)"])),
                       xOffset=alt.XOffset("kind:N", scale=alt.Scale(paddingInner=.08)),
                       tooltip=[alt.Tooltip("year:N", title="Fiscal year"), alt.Tooltip("kind:N", title="Kind"),
                                alt.Tooltip("approvals:Q", title="Approvals", format=",")])
               .properties(height=260))
    st.caption(f"USCIS names counted: {', '.join(profile['uscis_names'])}. {profile['industry']}, "
               f"headquartered in {profile['headquarters']}. Fiscal years run October to September.")


def pretty_employer(name: str) -> str:
    """USCIS names are upper case: 'AMAZON.COM SERVICES LLC' -> 'Amazon.com Services LLC'."""
    name = re.sub(r"\b(Llc|Llp|Lp|Usa|Us)\b", lambda m: m.group(0).upper(), name.title())
    return name.replace(".Com", ".com")


@st.fragment
def sponsor_rankings():
    st.html(label("Top sponsors of new H-1Bs", "leaderboard", f"Initial approvals in FY{h1b.LATEST_YEAR}"))
    left, right = st.columns(2)
    industry = left.selectbox("Industry", ["All industries", *MBA_INDUSTRIES])
    state = right.selectbox("State", ["All states", "NY", "CA", "WA", "MA", "IL", "TX", "NJ", "PA", "GA", "DC"])
    table = h1b.top_sponsors("" if industry == "All industries" else industry, "" if state == "All states" else state,
                             limit=15)
    table["employer"] = table["employer"].map(pretty_employer)
    st.dataframe(table[["employer", "initial_approvals", "approvals", "state", "industry"]], hide_index=True,
                 width="stretch", height=420, column_config={
                     "employer": st.column_config.TextColumn("Employer", width="medium"),
                     "initial_approvals": st.column_config.ProgressColumn(
                         f"New FY{str(h1b.LATEST_YEAR)[2:]}", format="%d", min_value=0, width="small",
                         help=f"Initial H-1B approvals (new hires) in FY{h1b.LATEST_YEAR}",
                         max_value=int(table["initial_approvals"].max() or 1)),
                     "approvals": st.column_config.NumberColumn(
                         f"All FY{str(h1b.LATEST_YEAR)[2:]}", format="%d", width="small",
                         help="Initial plus continuing approvals (extensions for current employees)"),
                     "state": st.column_config.TextColumn("State", width="small"), "industry": "Industry"})


def national_charts():
    trend = h1b.national_trend()
    trend["year"] = "FY" + trend["fiscal_year"].astype(str)
    with st.container(key="rownational"):
        left, right = st.columns(2)
        with left, st.container(border=True, key="card-national"):  # the charts take the theme's chart colors
            st.html(label("New H-1B approvals, all employers", "bar_chart", "Initial approvals: new hires"))
            show_chart(alt.Chart(trend).mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
                       .encode(x=alt.X("year:N", title=None, axis=YEAR_AXIS),
                               y=alt.Y("initial_approvals:Q", title=None),
                               tooltip=[alt.Tooltip("year:N", title="Fiscal year"),
                                        alt.Tooltip("initial_approvals:Q", title="New H-1B approvals", format=",")])
                       .properties(height=220))
        with right, st.container(border=True, key="card-denials"):
            st.html(label("Share of new H-1B petitions denied", "trending_down", "All employers, by fiscal year"))
            show_chart(alt.Chart(trend).mark_line(point=alt.OverlayMarkDef(filled=True, size=70), strokeWidth=2)
                       .encode(x=alt.X("year:N", title=None, axis=YEAR_AXIS),
                               y=alt.Y("initial_denial_rate:Q", title=None, axis=alt.Axis(format="%")),
                               tooltip=[alt.Tooltip("year:N", title="Fiscal year"),
                                        alt.Tooltip("initial_denial_rate:Q", title="Denied", format=".1%")])
                       .properties(height=220))
    wide = (h1b.industry_trend(MBA_INDUSTRIES)
            .pivot(index="industry", columns="fiscal_year", values="initial_approvals").fillna(0))
    first, last = wide.columns.min(), wide.columns.max()
    by_industry = pd.DataFrame({"industry": wide.index, "approvals": wide[last].astype(int).to_numpy(),
                                "change": (wide[last] / wide[first].where(wide[first] > 0) - 1).to_numpy()})
    by_industry["label"] = [f"{n:,}  ({c:+.0%} vs FY{first})" for n, c in
                            zip(by_industry["approvals"], by_industry["change"])]
    order = by_industry.sort_values("approvals", ascending=False)["industry"].tolist()
    base = alt.Chart(by_industry).encode(
        y=alt.Y("industry:N", sort=order, title=None,
                axis=alt.Axis(labelLimit=280, ticks=False, domain=False, labelPadding=6)),
        x=alt.X("approvals:Q", title=None, axis=None,
                scale=alt.Scale(domain=[0, int(by_industry["approvals"].max() * 1.45) or 1])),
        tooltip=[alt.Tooltip("industry:N", title="Industry"),
                 alt.Tooltip("approvals:Q", format=",", title=f"New H-1Bs FY{last}"),
                 alt.Tooltip("change:Q", format="+.0%", title=f"Change since FY{first}")])
    with st.container(border=True, key="card-industries"):
        st.html(label(f"New H-1B approvals in MBA-heavy industries, FY{last}", "factory",
                      "Professional and technical services include consulting and IT services firms."))
        # ui.CSS recolors chart text for the theme; this gray is the fallback, readable on light and dark
        show_chart((base.mark_bar(cornerRadiusEnd=4)
                    + base.mark_text(align="left", dx=5, color="#808495", fontSize=12).encode(text="label:N"))
                   .properties(height=250))


def with_visa_columns(frame: pd.DataFrame) -> pd.DataFrame:
    return frame.assign(posted_on=frame["posted"].dt.tz_convert("America/New_York").dt.strftime("%b %d"),
                        place=frame["location"].map(short_location),
                        sponsorship=[visa_label(s, int(n)) for s, n in zip(frame["visa"], frame["h1b_approvals"])],
                        said=[visa_words(q, n) for q, n in zip(frame["visa_quote"], frame["visa_employer"])])


VISA_COLUMNS = {
    "title": st.column_config.TextColumn("Role", width=300),
    "company": st.column_config.TextColumn("Company", width=112),
    "url": st.column_config.LinkColumn("Posting", display_text="Open ↗", width=70),
    "sponsorship": st.column_config.TextColumn("Sponsorship", width=190),
    "posted_on": st.column_config.TextColumn("Posted", width=80),
    "salary": st.column_config.TextColumn("Pay", width=116),
    "place": st.column_config.TextColumn("Location", width="medium"),
    "said": st.column_config.TextColumn("What the posting says about visas", width="large")}


def sponsor_friendly_jobs(jobs: pd.DataFrame):
    """jobs: the feed's last 14 days."""
    friendly = (jobs[jobs["visa"].isin(LIKELY_TO_SPONSOR)].assign(visa_rank=lambda f: f["visa"].map(rank))
                .sort_values(["visa_rank", "h1b_initial", "score"], ascending=[True, False, False]))
    ruled_out = jobs[jobs["visa"].isin(RULED_OUT)]
    at_sponsors = int((ruled_out["h1b_approvals"] >= 10).sum())
    st.subheader(f"{len(friendly):,} MBA roles from the last 14 days likely to sponsor", anchor=False)
    st.caption("Postings that say they sponsor visas, plus postings that don't say either way at employers with 10 or "
               f"more H-1B approvals in FY2022. Left out: {len(ruled_out):,} postings that rule out sponsorship or "
               f"require U.S. citizenship or a security clearance. {at_sponsors:,} of those are at employers with 10+ "
               "H-1B approvals, so the employer's H-1B record alone would have listed them. Past sponsorship doesn't "
               "guarantee a role will be sponsored, so ask the recruiter early.")
    by_company = (friendly.groupby("company").agg(roles=("id", "count"), new_h1bs=("h1b_initial", "first"))
                  .sort_values("new_h1bs", ascending=False).reset_index())
    left, right = st.columns([1, 1.9], gap="medium")
    with left, st.container(border=True, key="card-friendly-employers"):
        st.html(label("By employer", "domain", f"{len(by_company):,} employers, most new H-1Bs first"))
        st.dataframe(by_company, hide_index=True, width="stretch", height=460,
                     column_config={
                         "company": st.column_config.TextColumn("Employer", width=108),
                         "roles": st.column_config.NumberColumn("Roles", width=58),
                         "new_h1bs": st.column_config.ProgressColumn(
                             "New H-1Bs FY22", format="%d", min_value=0, width=150,
                             help="Initial H-1B approvals (new hires) in FY2022",
                             max_value=int(by_company["new_h1bs"].max() or 1))})
    with right, st.container(border=True, key="card-friendly-roles"):
        st.html(label("Roles", "work", "Says it sponsors first, then the employers with the most new H-1Bs"))
        st.dataframe(with_visa_columns(friendly)[["title", "company", "url", "sponsorship", "posted_on", "salary",
                                                  "place", "said"]],
                     hide_index=True, width="stretch", height=460, column_config=VISA_COLUMNS)
    with st.expander(f"Postings that rule out sponsorship ({len(ruled_out):,})", icon=":material/block:"):
        st.caption("Each one in the posting's own words. Some say they won't sponsor this role; others need U.S. "
                   "citizenship, a green card or U.S.-person status (often for export control), or a security "
                   "clearance, which only U.S. citizens can hold.")
        st.dataframe(with_visa_columns(ruled_out.sort_values(["company", "posted"], ascending=[True, False]))[
                         ["company", "title", "sponsorship", "said", "url"]],
                     hide_index=True, width="stretch", height=380, column_config=VISA_COLUMNS)


def basics():
    st.caption("The long-standing basics in one place. Several of these rules and fees are being changed or "
               "challenged in court in 2026 (see **What's changing**), so confirm the current rules with your DSO "
               "before you act.")
    tones = ["blue", "green", "violet", "amber"]
    cards = "".join(f'<div class="sch-card" style="--i:{i}"><span class="tile t-{tones[i % len(tones)]}">'
                    f'{esc(short)}</span><div class="ti">{esc(name)}</div><div class="meta">{esc(what)}</div>'
                    f'<div class="meta"><b>How:</b> {esc(how)}</div>'
                    f'<div class="meta"><b>Watch for:</b> {esc(watch)}</div></div>'
                    for i, (short, name, what, how, watch) in enumerate(BASICS))
    st.html(f'<div class="sch-grid four">{cards}</div>')
    with st.container(border=True, key="card-sources"):
        st.html(label("Official sources", "link", "Where these rules are published"))
        st.markdown("\n".join(f"- [{name}]({url})" for name, url in OFFICIAL_LINKS))


def render():
    recent = this_week(job_feed().jobs(), 14)
    rules, headlines = federal_register(), visa_news()
    open_comments = sum(1 for r in rules if r.get("comments_close") and date.fromisoformat(r["comments_close"]) >= date.today())
    st.html(page_header("International Hub", "What's changing for F-1 students, which employers sponsor H-1B visas "
                        "(from USCIS's own records), and open MBA roles likely to sponsor."))
    st.html(kpis([
        ("gavel", "navy", f"{len(rules)}", "Official updates this year", "Federal Register rules and notices"),
        ("campaign", "amber", f"{open_comments}", "Open for public comment", "you can still weigh in"),
        ("verified", "green", f"{int(recent['visa'].isin(LIKELY_TO_SPONSOR).sum()):,}", "Roles likely to sponsor",
         "MBA roles from the last 14 days"),
        ("domain", "blue", f"{h1b.employer_count():,}", "Employers in USCIS data",
         "H-1B records, FY2019–FY2022")]))
    st.html(callout("General information, not legal advice. For decisions about your own status, talk to an "
                    "immigration attorney or the", "International Services Office", "https://iso.rochester.edu/"))

    tabs = st.tabs([":material/newspaper: What's changing", ":material/domain: Who sponsors H-1Bs",
                    ":material/verified: Sponsor-friendly jobs", ":material/menu_book: CPT · OPT · H-1B basics"])
    with tabs[0]:
        brief_slot = whats_changing(rules, headlines)
    with tabs[1]:
        with st.container(key="rowsponsors"):
            left, right = st.columns([1.15, 1], gap="medium")
            with left, st.container(border=True, key="card-lookup"):
                sponsor_lookup()
            with right, st.container(border=True, key="card-rankings"):
                sponsor_rankings()
        national_charts()
        st.caption("Source: USCIS H-1B Employer Data Hub, FY2019-FY2022, the latest complete years USCIS publishes "
                   "as downloadable files (its FY2023 file covers only part of that year). Approvals and denials are "
                   "counted by the fiscal year USCIS decided them.")
    with tabs[2]:
        sponsor_friendly_jobs(recent)
    with tabs[3]:
        basics()
    if rules or headlines:  # last, so every tab is on screen while the AI writes
        with brief_slot:
            visa_ai_brief(rules, headlines)
