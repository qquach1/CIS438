"""The title page: the hub in a sentence, two ways in, and a door to each of its five parts. It imports only light
modules, so it shows at once, even while the rest of the app (LangChain, LangGraph, pandas) is still loading."""
import streamlit as st

import nav
from ui import SEAL, data_uri, typeset

# (page, title, one line)
DOORS = [
    ("jobs", "Jobs of the Week", "MBA-track roles from about 80 employers, ranked by fit and checked for sponsorship."),
    ("international", "International Hub", "What's changing for F-1 students, and which employers really sponsor "
                                           "H-1B visas."),
    ("tracker", "Application Tracker", "Apply anywhere. An AI email router moves each application along and "
                                       "writes your interview prep."),
    ("network", "Networking", "See who you know at every company that's hiring, and keep each coffee chat "
                              "moving."),
    ("copilot", "Career Copilot", "Ask anything. Four AI agents answer from the same live data as the dashboards."),
]

LEAD = ("This week's MBA roles, who actually sponsors H-1B visas, every application you've sent and who you know "
        "at each company, kept current for you. Ask the AI Copilot anything about any of it.")

# Navy in both the light and the dark theme: the title page is the brand's moment. Type follows the app's system
# (ui.py): Source Serif 4 for the headline, Inter for everything else.
CSS = """
<style>
.stApp section[data-testid="stSidebar"], .stApp [data-testid="stSidebarCollapsedControl"],
.stApp [data-testid="stExpandSidebarButton"], .stApp header[data-testid="stHeader"] { display: none !important; }
.stApp { --w-ink: #F5F7FC; --w-muted: #B9C5E3; --w-faint: #8294C0; --w-line: rgba(255, 255, 255, .13);
  --w-yellow: #FFD82B; color-scheme: dark; background: #000F33; }
.stApp [data-testid="stMain"] {
  background: radial-gradient(72rem 44rem at 92% -14%, rgba(2, 27, 195, .62), transparent 62%),
              radial-gradient(56rem 36rem at -12% 112%, rgba(0, 102, 253, .26), transparent 62%),
              linear-gradient(180deg, #001B56 0%, #000F33 72%); }
/* a faint blueprint grid, and a slow yellow glow */
.stApp [data-testid="stMain"]::before { content: ""; position: fixed; inset: 0; z-index: 0; pointer-events: none;
  background-image: linear-gradient(rgba(255, 255, 255, .05) 1px, transparent 1px),
                    linear-gradient(90deg, rgba(255, 255, 255, .05) 1px, transparent 1px);
  background-size: 76px 76px;
  -webkit-mask-image: radial-gradient(ellipse 75% 65% at 62% 22%, #000 12%, transparent 72%);
          mask-image: radial-gradient(ellipse 75% 65% at 62% 22%, #000 12%, transparent 72%); }
.stApp [data-testid="stMain"]::after { content: ""; position: fixed; z-index: 0; pointer-events: none;
  width: 44rem; height: 44rem; right: -14rem; top: -16rem; border-radius: 50%;
  background: radial-gradient(circle, rgba(255, 216, 43, .17), transparent 64%);
  animation: sch-w-drift 18s ease-in-out infinite alternate; }
@keyframes sch-w-drift { to { transform: translate(-10rem, 8rem) scale(1.12); } }
@keyframes sch-w-draw { from { background-size: 0% .085em; } }
.stApp [data-testid="stMainBlockContainer"] { position: relative; z-index: 1; max-width: 78rem; margin: 0 auto;
  padding: 1.6rem 3rem 2rem; }

/* the brand bar */
.sch-w-bar { display: flex; align-items: center; justify-content: space-between; gap: 1rem;
  animation: sch-fade .7s var(--sch-ease) backwards; }
.sch-w-bar .brand { display: flex; align-items: center; gap: .8rem; }
.sch-w-bar img { width: 2.75rem; height: 2.75rem; border-radius: 50%; background: #FFFFFF;
  box-shadow: 0 0 0 1px rgba(255, 255, 255, .3), 0 8px 24px -8px rgba(0, 0, 0, .7); }
.sch-w-bar .name { font-family: var(--sch-serif); font-size: 1.22rem; font-weight: 700; letter-spacing: -.01em;
  line-height: 1.15; color: var(--w-ink); }
.sch-w-bar .what { font-size: .76rem; color: var(--w-muted); }
.sch-w-bar .tag { display: inline-flex; align-items: center; gap: .5rem; padding: .42rem .9rem; border-radius: 999px;
  border: 1px solid var(--w-line); background: rgba(255, 255, 255, .04); font-size: .78rem; font-weight: 600;
  color: var(--w-muted); }
.sch-w-bar .tag i { width: .45rem; height: .45rem; border-radius: 50%; background: var(--w-yellow); }

/* the headline: Heading 1 in the serif, with an italic phrase the yellow rule underlines */
.sch-w-hero { max-width: 58rem; padding: clamp(2rem, 8vh, 6.5rem) 0 1.9rem; }
.sch-w-hero .eyebrow { display: flex; align-items: center; gap: .8rem; margin: 0 0 1.35rem; font-size: .74rem;
  font-weight: 700; letter-spacing: .16em; text-transform: uppercase; color: var(--w-yellow);
  animation: sch-rise .7s .1s var(--sch-ease) backwards; }
.sch-w-hero .eyebrow::before { content: ""; width: 2.5rem; height: 1px; background: currentColor; opacity: .75; }
.stApp .sch-w-hero h1 { margin: 0; padding: 0; font-family: var(--sch-serif);
  font-size: clamp(2.75rem, min(1.1rem + 5.4vw, 11vh), 5.75rem); font-weight: 700; line-height: .98;
  letter-spacing: -.028em;
  color: var(--w-ink); text-wrap: balance; animation: sch-rise .85s .18s var(--sch-ease) backwards; }
.sch-w-hero h1 em { font-style: italic; font-weight: 600; letter-spacing: -.02em; color: #FFFFFF;
  background: linear-gradient(var(--w-yellow), var(--w-yellow)) no-repeat 0 94% / 100% .085em;
  -webkit-box-decoration-break: clone; box-decoration-break: clone;
  animation: sch-w-draw 1s .8s var(--sch-ease) backwards; }
.sch-w-hero .lead { max-width: 40rem; margin: 1.5rem 0 0; font-size: clamp(1.04rem, .95rem + .3vw, 1.19rem);
  line-height: 1.6; color: var(--w-muted); text-wrap: balance; animation: sch-rise .85s .3s var(--sch-ease) backwards; }

/* two ways in: st.page_link, styled as buttons. Told apart by where they go: the hub's first page, or the Copilot. */
.st-key-welcome-cta { gap: .75rem; animation: sch-rise .85s .42s var(--sch-ease) backwards; }
.st-key-welcome-cta > [data-testid="stElementContainer"] { margin: 0; }
.st-key-welcome-cta a { display: inline-flex; align-items: center; justify-content: center; gap: .6rem;
  min-height: 3.15rem; padding: .7rem 1.6rem; border: 1px solid transparent; border-radius: 999px; white-space: nowrap;
  text-decoration: none;
  transition: transform .25s var(--sch-ease), background-color .25s, border-color .25s, box-shadow .25s; }
.st-key-welcome-cta a, .st-key-welcome-cta a * { font-size: 1rem; font-weight: 600; letter-spacing: -.005em; }
.st-key-welcome-cta a [data-testid="stIconMaterial"] { font-size: 1.2rem; }
.st-key-welcome-cta a > span:first-child { transition: transform .25s var(--sch-ease); }
.st-key-welcome-cta a[href$="jobs"] { background: var(--w-yellow);
  box-shadow: 0 12px 32px -12px rgba(255, 216, 43, .6); }
.st-key-welcome-cta a[href$="jobs"], .st-key-welcome-cta a[href$="jobs"] * { color: #001E5F !important; }
.st-key-welcome-cta a[href$="jobs"] > span:first-child { order: 2; }  /* the arrow after the words */
.st-key-welcome-cta a[href$="jobs"]:hover { background: #FFE45C; transform: translateY(-2px);
  box-shadow: 0 16px 36px -12px rgba(255, 216, 43, .7); }
.st-key-welcome-cta a[href$="jobs"]:hover > span:first-child { transform: translateX(4px); }
.st-key-welcome-cta a[href$="copilot"] { border: 1px solid rgba(255, 255, 255, .3);
  background: rgba(255, 255, 255, .05); }
.st-key-welcome-cta a[href$="copilot"], .st-key-welcome-cta a[href$="copilot"] * { color: var(--w-ink) !important; }
.st-key-welcome-cta a[href$="copilot"] [data-testid="stIconMaterial"] { color: var(--w-yellow) !important; }
.st-key-welcome-cta a[href$="copilot"]:hover { background: rgba(255, 255, 255, .1);
  border-color: rgba(255, 255, 255, .5); transform: translateY(-2px); }
.st-key-welcome-cta a:focus-visible { outline: 2px solid var(--w-yellow); outline-offset: 3px; }

/* five doors: the card is drawn in HTML; an invisible st.page_link covers it, so the whole card is the link */
.st-key-row-doors { margin-top: clamp(2rem, 6vh, 4.5rem); padding-top: 1.6rem; border-top: 1px solid var(--w-line); }
.stApp [class*="st-key-door-"] { position: relative; padding: 1.35rem 1.4rem 1.45rem; border-radius: 18px;
  background: linear-gradient(180deg, rgba(255, 255, 255, .075), rgba(255, 255, 255, .025));
  border: 1px solid var(--w-line); -webkit-backdrop-filter: blur(8px); backdrop-filter: blur(8px);
  transition: transform .35s var(--sch-ease), border-color .35s, box-shadow .35s;
  animation: sch-rise .85s .5s var(--sch-ease) backwards; }
.st-key-row-doors [data-testid="stColumn"]:nth-child(2) [class*="st-key-door-"] { animation-delay: .58s; }
.st-key-row-doors [data-testid="stColumn"]:nth-child(3) [class*="st-key-door-"] { animation-delay: .66s; }
.st-key-row-doors [data-testid="stColumn"]:nth-child(4) [class*="st-key-door-"] { animation-delay: .74s; }
.st-key-row-doors [data-testid="stColumn"]:nth-child(5) [class*="st-key-door-"] { animation-delay: .82s; }
.stApp [class*="st-key-door-"]:hover { transform: translateY(-4px); border-color: rgba(255, 216, 43, .5);
  box-shadow: 0 26px 50px -26px rgba(0, 0, 0, .8); }
.stApp [class*="st-key-door-"]:has(a:focus-visible) { outline: 2px solid var(--w-yellow); outline-offset: 3px; }
.stApp [class*="st-key-door-"] [data-testid="stElementContainer"]:has([data-testid="stPageLink"]) {
  position: absolute; inset: 0; z-index: 2; width: auto !important; margin: 0; }
.stApp [class*="st-key-door-"] [data-testid="stPageLink"],
.stApp [class*="st-key-door-"] [data-testid="stPageLink"] * { width: 100%; height: 100%; max-width: none; margin: 0; }
.stApp [class*="st-key-door-"] [data-testid="stPageLink"] a { display: block; opacity: 0; border-radius: 18px; }
.sch-w-door .top { display: flex; align-items: baseline; justify-content: space-between; }
.sch-w-door .num { font-family: var(--sch-serif); font-size: 2.2rem; font-style: italic; font-weight: 500;
  line-height: 1; color: var(--w-yellow); font-variant-numeric: lining-nums; }
.sch-w-door .go { font-size: 1.25rem; color: var(--w-faint); transition: transform .35s var(--sch-ease), color .35s; }
.stApp [class*="st-key-door-"]:hover .go { transform: translateX(4px); color: var(--w-yellow); }
.sch-w-door .t { margin-top: 1.3rem; font-size: 1.06rem; font-weight: 650; letter-spacing: -.012em;
  color: var(--w-ink); }
.sch-w-door p { margin: .45rem 0 0; font-size: .88rem; line-height: 1.55; color: var(--w-muted); }

.sch-w-foot { margin-top: 2.6rem; font-size: .74rem; line-height: 1.6; color: var(--w-faint); text-align: center;
  text-wrap: balance; animation: sch-fade 1s .9s var(--sch-ease) backwards; }

@media (max-width: 640px) {
  .stApp [data-testid="stMainBlockContainer"] { padding: 1.1rem 1.2rem 2rem; }
  .sch-w-bar .tag { display: none; }
  .sch-w-hero { padding: 2.75rem 0 1.4rem; }
  .sch-w-hero .eyebrow { margin-bottom: 1.1rem; letter-spacing: .1em; }
  .sch-w-hero .eyebrow::before { display: none; }
  .st-key-welcome-cta > * { flex: 1 1 100%; }
  .st-key-welcome-cta [data-testid="stPageLink"], .st-key-welcome-cta [data-testid="stPageLink"] > div,
  .st-key-welcome-cta a { width: 100%; }
  .stApp [class*="st-key-door-"] { padding: 1.15rem 1.2rem 1.25rem; }
  .sch-w-door .t { margin-top: 1rem; }
}
</style>
"""


def hero() -> str:
    return (f'<header class="sch-w-bar"><div class="brand"><img src="{data_uri(SEAL)}" alt="">'
            '<div><div class="name">Simon Career Hub</div><div class="what">MBA recruiting dashboard</div></div></div>'
            '<span class="tag"><i aria-hidden="true"></i>A CIS438 capstone</span></header>'
            '<section class="sch-w-hero"><p class="eyebrow">For Simon Business School MBA students</p>'
            '<h1>Your MBA search, <em>in one chill place.</em></h1>'
            f'<p class="lead">{typeset(LEAD)}</p></section>')


def door(number: int, title: str, line: str) -> str:
    return (f'<div class="sch-w-door"><div class="top"><span class="num">{number:02d}</span>'
            f'<span class="go" aria-hidden="true">→</span></div><div class="t">{typeset(title)}</div>'
            f'<p>{typeset(line)}</p></div>')


def render():
    st.html(CSS + hero())
    with st.container(key="welcome-cta", horizontal=True):
        st.page_link(nav.PAGES["jobs"], label="Enter the hub", icon=":material/arrow_forward:")
        st.page_link(nav.PAGES["copilot"], label="Ask the Copilot", icon=":material/auto_awesome:")
    with st.container(key="row-doors"):
        for column, (number, (page, title, line)) in zip(st.columns(len(DOORS), gap="medium"), enumerate(DOORS, 1)):
            with column, st.container(key=f"door-{page}"):
                st.html(door(number, title, line))
                st.page_link(nav.PAGES[page], label=f"Open {title}")
    st.html('<div class="sch-w-foot">A CIS438 student project, not an official University of Rochester or Simon '
            'Business School service. Visa information is general, not legal advice.</div>')
