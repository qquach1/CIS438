"""Shared look and helpers: the theme's CSS, the page banner, cards, badges and small formatting functions."""
import base64
import html
import inspect
import re
from datetime import datetime, timezone
from functools import cache
from pathlib import Path

import pandas as pd

from sponsorship import STATUSES, explain, label as visa_label

ASSETS = Path(__file__).parent / "assets"
SEAL = ASSETS / "seal.png"  # the University of Rochester seal, cropped to its circle
FAVICON = ASSETS / "seal-64.png"
# The sidebar's "Built by" card, with assets/creator.jpg
CREATOR = {"name": "", "line": "CIS438 capstone · Simon Business School", "link": ""}

# Accents that read on the light and the dark theme alike
STAGE_COLORS = {"Saved": "#8A94AD", "Applied": "#0066FD", "Assessment": "#66A2FF", "Interview": "#FFC200",
                "Offer": "#1FA971", "Rejected": "#E05252"}
STAGE_ICONS = {"Saved": "bookmark", "Applied": "send", "Assessment": "quiz", "Interview": "forum",
               "Offer": "celebration", "Rejected": "block"}  # Material Symbols names
FUNCTION_ORDER = ["Product", "Strategy & Ops", "Corp Dev & Finance", "Consulting", "Marketing",
                  "Biz Dev & Partnerships", "General Management", "Operations", "Analytics", "Other MBA role"]

# Colors and type follow the University of Rochester brand (brand.rochester.edu): URochester Navy and Dandelion
# Yellow, Meliora Blue for interaction, uppercase eyebrow labels, a short yellow bar under headings, stacked yellow
# bands and square corners. Streamlit sets `color-scheme` on .stApp to the active theme, so light-dark() picks
# each color for the light or the dark theme.
CSS = """
<style>
.stApp {
  --sch-navy: #001E5F; --sch-blue: #021BC3; --sch-azure: #0066FD; --sch-cornflower: #66A2FF;
  --sch-yellow: #FFD82B; --sch-gold: #FFC200; --sch-lemon: #FFE95F; --sch-butter: #FFF3B1;
  --sch-ink: light-dark(#16213D, #E8EDFA);
  --sch-heading: light-dark(#001E5F, #FFFFFF);
  --sch-muted: light-dark(#4F5B7A, #A9B5D4);
  --sch-surface: light-dark(#FFFFFF, #0C1838);
  --sch-panel: light-dark(#F1F4F9, #101D45);
  --sch-line: light-dark(#D9DFEA, #24345F);
  --sch-accent: light-dark(#021BC3, #7DB0FF);
  --sch-rule: light-dark(#001E5F, #66A2FF);
  --sch-shadow: light-dark(rgba(0, 30, 95, .22), rgba(0, 0, 0, .6));
  --sch-serif: "Newsreader", Georgia, "Times New Roman", serif;
  --sch-ease: cubic-bezier(.22, .8, .24, 1);
}
.stApp ::selection { background: #FFD82B; color: #001E5F; }

@keyframes sch-rise { from { opacity: 0; transform: translateY(12px); } to { opacity: 1; transform: none; } }
@keyframes sch-grow { from { transform: scaleX(0); } to { transform: scaleX(1); } }
@keyframes sch-sheen { from { transform: translateX(-130%) skewX(-18deg); } to { transform: translateX(330%) skewX(-18deg); } }

/* ---------------------------------------------------------------- app bar and page links */
header[data-testid="stHeader"] {
  background: light-dark(rgba(255, 255, 255, .86), rgba(7, 17, 43, .86));
  backdrop-filter: saturate(1.4) blur(12px); -webkit-backdrop-filter: saturate(1.4) blur(12px);
  border-bottom: 1px solid var(--sch-line);
}
a[data-testid="stTopNavLink"] { position: relative; border-radius: 0; transition: background-color .2s, color .2s; }
a[data-testid="stTopNavLink"] p { font-weight: 600; }
a[data-testid="stTopNavLink"][aria-current="page"] { background: transparent; }
a[data-testid="stTopNavLink"][aria-current="page"] p { color: var(--sch-heading); }
a[data-testid="stTopNavLink"][aria-current="page"] [data-testid="stIconMaterial"] { color: var(--sch-accent); }
a[data-testid="stTopNavLink"]::after {
  content: ""; position: absolute; left: .55rem; right: .55rem; bottom: 0; height: 3px;
  background: light-dark(#021BC3, #FFD82B); transform: scaleX(0); transition: transform .35s var(--sch-ease);
}
a[data-testid="stTopNavLink"]:hover::after { transform: scaleX(.3); }
a[data-testid="stTopNavLink"][aria-current="page"]::after { transform: scaleX(1); }

/* ---------------------------------------------------------------- sidebar (navy in both themes) */
section[data-testid="stSidebar"] > div:first-child {
  background-image: radial-gradient(28rem 18rem at 0% 0%, rgba(0, 102, 253, .32), transparent 70%);
}
.sch-side { color: #EEF2FF; animation: sch-rise .6s var(--sch-ease) backwards; }
.sch-side-brand .eyebrow { font-size: .66rem; font-weight: 800; letter-spacing: .16em; text-transform: uppercase;
  color: #FFD82B; }
.sch-side-brand .name { font-family: var(--sch-serif); font-size: 1.65rem; font-weight: 600; line-height: 1.1;
  color: #FFFFFF; margin: .3rem 0 .6rem; }
.sch-side-brand .sch-bands { position: static; width: 9rem; }
.sch-side-brand p { margin: .75rem 0 0; font-size: .84rem; line-height: 1.5; color: #C9D4F2; }
.sch-side-sec { margin-top: 1.4rem; }
.sch-side-label { display: flex; align-items: center; gap: .55rem; margin-bottom: .45rem; font-size: .64rem;
  font-weight: 800; letter-spacing: .16em; text-transform: uppercase; color: #9FB4E8; }
.sch-side-label::after { content: ""; flex: 1; height: 1px; background: rgba(255, 255, 255, .14); }
.sch-side-text { font-size: .86rem; line-height: 1.45; }
.sch-side-list { list-style: none; margin: 0; padding: 0; }
.sch-side-list li { display: flex; gap: .55rem; margin: 0 0 .45rem; padding: 0; font-size: .84rem; line-height: 1.4;
  color: #E3E9FB; }
.sch-side-list .sch-icon { color: #FFD82B; font-size: 1.05rem; margin-top: .05rem; }
.sch-creator { display: flex; align-items: center; gap: .8rem; margin-top: 1.6rem; padding: .75rem .8rem;
  background: rgba(255, 255, 255, .06); border: 1px solid rgba(255, 255, 255, .12); border-left: 3px solid #FFD82B; }
.sch-creator img { flex: none; width: 3.3rem; height: 3.3rem; border-radius: 50%; object-fit: cover;
  border: 2px solid #FFD82B; }
.sch-creator .sch-side-label { margin-bottom: .2rem; }
.sch-creator .sch-side-label::after { display: none; }
.sch-creator .who { font-size: .92rem; font-weight: 700; line-height: 1.25; color: #FFFFFF; }
.sch-creator .what { margin-top: .1rem; font-size: .76rem; line-height: 1.35; color: #B9C7EC; }
.sch-creator a { color: #FFD82B; font-size: .76rem; font-weight: 600; text-decoration: none; }
.sch-creator a:hover { text-decoration: underline; }
.sch-side-note { margin-top: 1.4rem; font-size: .72rem; line-height: 1.5; color: #9FB0DA; }

/* ---------------------------------------------------------------- page banner */
.sch-hero { position: relative; overflow: hidden; isolation: isolate; margin-bottom: .4rem;
  padding: 1.6rem 1.9rem 2rem; border-radius: 4px; color: #FFFFFF; background: #001E5F;
  box-shadow: 0 26px 40px -32px rgba(0, 30, 95, .95), inset 0 0 0 1px light-dark(transparent, rgba(255, 255, 255, .08));
  animation: sch-rise .6s var(--sch-ease) backwards; }
.sch-hero.live { animation: none; }
.sch-hero.live::after { display: none; }
.sch-hero::before { content: ""; position: absolute; inset: 0; z-index: -1;
  background: radial-gradient(60rem 22rem at 105% -25%, rgba(0, 102, 253, .55), transparent 62%),
              radial-gradient(32rem 18rem at -5% 125%, rgba(2, 27, 195, .55), transparent 70%); }
.sch-hero::after { content: ""; position: absolute; top: 0; bottom: 0; left: 0; width: 35%; z-index: -1;
  pointer-events: none; background: linear-gradient(100deg, transparent, rgba(255, 255, 255, .11), transparent);
  animation: sch-sheen 1.9s .4s var(--sch-ease) both; }
.sch-eyebrow { display: flex; flex-wrap: wrap; align-items: center; gap: .3rem .65rem; font-size: .7rem;
  font-weight: 800; letter-spacing: .16em; text-transform: uppercase; color: #FFD82B; }
.sch-eyebrow > span { white-space: nowrap; }
.sch-eyebrow i { width: 1.4rem; height: 2px; background: currentColor; opacity: .7; }
.sch-sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
.sch-hero h1 { margin: .45rem 0 .5rem; padding: 0; font-family: var(--sch-serif); font-size: 2.45rem;
  font-weight: 600; line-height: 1.08; letter-spacing: -.012em; color: #FFFFFF; }
.sch-hero p { margin: 0; max-width: 52rem; font-size: 1rem; line-height: 1.55; color: #D3DCF7; }
.sch-stats { display: flex; flex-wrap: wrap; row-gap: 1rem; margin-top: 1.3rem; }
.sch-stat { min-width: 7rem; padding: 0 1.4rem; border-left: 1px solid rgba(255, 255, 255, .18);
  animation: sch-rise .55s var(--sch-ease) backwards; animation-delay: calc(.2s + var(--i, 0) * 70ms); }
.sch-stat:first-child { padding-left: 0; border-left: 0; }
.sch-stat b { display: block; font-family: var(--sch-serif); font-size: 2.05rem; font-weight: 600; line-height: 1.05;
  color: #FFFFFF; font-variant-numeric: lining-nums tabular-nums; }
.sch-stat span { display: block; max-width: 10rem; margin-top: .25rem; font-size: .76rem; line-height: 1.3;
  color: #B8C6EE; }
.sch-bands { position: absolute; left: 0; right: 0; bottom: 0; display: grid; }
.sch-bands i { display: block; transform-origin: left; animation: sch-grow 1s var(--sch-ease) backwards; }
.sch-bands i:nth-child(1) { width: 38%; height: 3px; background: #FFF3B1; animation-delay: .5s; }
.sch-bands i:nth-child(2) { width: 68%; height: 3px; background: #FFE95F; animation-delay: .4s; }
.sch-bands i:nth-child(3) { width: 100%; height: 5px; background: #FFD82B; animation-delay: .3s; }
@media (max-width: 640px) {
  .sch-hero { padding: 1.25rem 1.2rem 1.7rem; }
  .sch-eyebrow { flex-direction: column; align-items: flex-start; gap: .15rem; }
  .sch-eyebrow i { display: none; }
  .sch-hero h1 { font-size: 1.85rem; }
  .sch-stat { padding: 0 .9rem; }
}

/* ---------------------------------------------------------------- headings and labels */
[data-testid="stHeading"] h3 { color: var(--sch-heading); letter-spacing: -.005em; }
[data-testid="stHeading"] h3::after { content: ""; display: block; width: 2.6rem; height: 4px; margin-top: .45rem;
  background: #FFD82B; transform-origin: left; animation: sch-grow .8s .1s var(--sch-ease) backwards; }
.sch-label { display: flex; align-items: center; gap: .5rem; font-size: .7rem; font-weight: 800;
  letter-spacing: .12em; text-transform: uppercase; color: var(--sch-heading); }
.sch-label::before { content: ""; flex: none; width: .55rem; height: .55rem; background: #FFD82B; }
.sch-icon { display: inline-block; font-family: "Material Symbols Rounded"; font-weight: normal; font-style: normal;
  font-size: 1.1em; line-height: 1; letter-spacing: normal; text-transform: none; white-space: nowrap;
  vertical-align: -.18em; direction: ltr; font-feature-settings: "liga"; -webkit-font-smoothing: antialiased; }

/* ---------------------------------------------------------------- cards and chips */
.sch-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 1rem; }
.sch-grid.four { grid-template-columns: repeat(4, minmax(0, 1fr)); }
@media (max-width: 980px) { .sch-grid.four { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 640px) { .sch-grid, .sch-grid.four { grid-template-columns: 1fr; } }
.sch-card { position: relative; box-sizing: border-box; height: 100%; padding: .9rem 1rem .85rem;
  background: var(--sch-surface); border: 1px solid var(--sch-line); border-top: 3px solid var(--sch-rule);
  border-radius: 4px; box-shadow: 0 1px 2px var(--sch-shadow);
  transition: transform .25s var(--sch-ease), box-shadow .25s var(--sch-ease), border-color .25s;
  animation: sch-rise .5s var(--sch-ease) backwards; animation-delay: calc(var(--i, 0) * 60ms); }
.sch-card:hover { transform: translateY(-3px); border-top-color: #FFD82B; box-shadow: 0 18px 30px -22px var(--sch-shadow); }
.sch-card .co { font-size: .68rem; font-weight: 800; letter-spacing: .1em; text-transform: uppercase;
  color: var(--sch-accent); }
.sch-card .ti { margin: .25rem 0 .4rem; font-size: 1.02rem; font-weight: 650; line-height: 1.3; color: var(--sch-heading); }
.sch-card .meta { font-size: .8rem; line-height: 1.45; color: var(--sch-muted); }
.sch-card.job .ti { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.sch-card.job .meta { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sch-card .says { margin-top: .45rem; font-size: .74rem; font-style: italic; line-height: 1.4; color: var(--sch-muted);
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.sch-chip { display: inline-block; margin: .35rem .3rem 0 0; padding: .1rem .5rem; border-radius: 2px;
  font-size: .72rem; font-weight: 600; line-height: 1.4;
  background: light-dark(#EDF2FF, rgba(102, 162, 255, .13)); color: light-dark(#0A2A8F, #C4DAFF);
  border: 1px solid light-dark(#D3DEFC, rgba(102, 162, 255, .3)); }
.sch-chip.gold { background: light-dark(#FFF3B1, rgba(255, 216, 43, .14)); color: light-dark(#5C4700, #FFE95F);
  border-color: light-dark(#F2D964, rgba(255, 216, 43, .38)); }
.sch-chip.green { background: light-dark(#E3F5EC, rgba(52, 199, 120, .14)); color: light-dark(#0B5E3A, #93E3B9);
  border-color: light-dark(#BCE5CF, rgba(52, 199, 120, .34)); }
.sch-chip.violet { background: light-dark(#F0EBFF, rgba(150, 120, 255, .16)); color: light-dark(#4B2BB8, #CFC0FF);
  border-color: light-dark(#DDD2FF, rgba(150, 120, 255, .36)); }
.sch-chip.red { background: light-dark(#FDECEC, rgba(255, 99, 99, .14)); color: light-dark(#9B1C1C, #FFB8B8);
  border-color: light-dark(#F4C6C6, rgba(255, 99, 99, .36)); }
.sch-chip.gray { background: light-dark(#F1F4F9, rgba(255, 255, 255, .06)); color: light-dark(#475273, #B4BED8);
  border-color: light-dark(#DDE3EE, rgba(255, 255, 255, .15)); }

/* ---------------------------------------------------------------- AI briefs (in st.container(key="brief_...")) */
[class*="st-key-brief"] { padding: 1rem 1.25rem .35rem; background: var(--sch-panel); border-left: 4px solid #FFD82B;
  border-radius: 0 4px 4px 0; animation: sch-rise .5s var(--sch-ease) backwards; }
.sch-brief { display: flex; flex-wrap: wrap; align-items: center; gap: .65rem; }
.sch-brief .tag { display: inline-flex; align-items: center; gap: .3rem; padding: .2rem .5rem; font-size: .66rem;
  font-weight: 800; letter-spacing: .12em; text-transform: uppercase; background: #FFD82B; color: #001E5F; }
.sch-brief h4 { margin: 0; padding: 0; font-family: var(--sch-serif); font-size: 1.25rem; font-weight: 600;
  color: var(--sch-heading); }

/* ---------------------------------------------------------------- application tracker */
.sch-col-head { display: flex; justify-content: space-between; align-items: center; gap: .4rem; margin-bottom: .5rem;
  padding: .5rem .65rem; background: var(--sch-panel); border-top: 3px solid var(--stage); font-size: .68rem;
  font-weight: 800; letter-spacing: .1em; text-transform: uppercase; color: var(--sch-heading); }
.sch-col-head .sch-icon { margin-right: .3rem; font-size: 1.1rem; color: var(--stage); }
.sch-col-head .n { font-family: var(--sch-serif); font-size: 1.2rem; font-weight: 600; letter-spacing: 0; }
.sch-app { margin-bottom: .5rem; padding: .6rem .7rem; font-size: .82rem; color: var(--sch-ink);
  background: var(--sch-surface); border: 1px solid var(--sch-line); border-left: 3px solid var(--stage);
  border-radius: 4px; transition: transform .2s var(--sch-ease), box-shadow .2s var(--sch-ease);
  animation: sch-rise .45s var(--sch-ease) backwards; animation-delay: calc(var(--i, 0) * 50ms); }
.sch-app:hover { transform: translateY(-2px); box-shadow: 0 12px 22px -18px var(--sch-shadow); }
.sch-app b { display: block; font-size: .92rem; color: var(--sch-heading); }
.sch-app b .sch-icon { color: var(--stage); margin-right: .2rem; }
.sch-app .when { margin-top: .2rem; font-size: .74rem; color: var(--sch-muted); }
.sch-app .next { margin-top: .35rem; padding: .3rem .45rem; font-size: .74rem; background: var(--sch-panel); }
.sch-app .next .sch-icon { color: var(--sch-accent); margin-right: .25rem; }

/* ---------------------------------------------------------------- International Hub */
.sch-rule { margin-bottom: .55rem; padding: .75rem .9rem; background: var(--sch-surface); border: 1px solid var(--sch-line);
  border-left: 3px solid var(--sch-rule); border-radius: 4px; transition: border-color .2s, transform .25s var(--sch-ease);
  animation: sch-rise .45s var(--sch-ease) backwards; animation-delay: calc(var(--i, 0) * 40ms); }
.sch-rule:hover { border-left-color: #FFD82B; transform: translateX(3px); }
.sch-rule a { font-weight: 650; color: var(--sch-heading); text-decoration: none; }
.sch-rule a:hover { color: var(--sch-accent); text-decoration: underline; }
.sch-rule .meta { margin-top: .2rem; font-size: .78rem; color: var(--sch-muted); }
.sch-scroll { max-height: 760px; overflow-y: auto; padding-right: .5rem; }
.sch-news { padding: .6rem 0; border-bottom: 1px solid var(--sch-line); font-size: .92rem; }
.sch-news a { font-weight: 600; color: var(--sch-heading); text-decoration: none; }
.sch-news a:hover { color: var(--sch-accent); text-decoration: underline; }
.sch-news .meta { margin-top: .15rem; font-size: .76rem; color: var(--sch-muted); }
.sch-note { margin-left: .3rem; font-size: .8rem; color: var(--sch-muted); }

/* ---------------------------------------------------------------- Streamlit's own widgets */
/* Tabs: react-aria in Streamlit 1.6x, BaseWeb before */
[data-testid="stTab"] p, [data-testid="stTabs"] [data-baseweb="tab"] p { font-weight: 600; }
[data-testid="stTab"][aria-selected="true"] p,
[data-testid="stTabs"] [data-baseweb="tab"][aria-selected="true"] p { color: var(--sch-heading); }
[data-testid="stTab"][aria-selected="true"] [role="img"] { color: var(--sch-accent); }
[data-testid="stTab"] .react-aria-SelectionIndicator,
[data-testid="stTabs"] [data-baseweb="tab-highlight"] { height: 3px; background-color: light-dark(#021BC3, #FFD82B); }
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-secondary"], [data-testid="stBaseLinkButton-primary"],
[data-testid="stBaseLinkButton-secondary"], [data-testid="stBaseButton-primaryFormSubmit"],
[data-testid="stBaseButton-secondaryFormSubmit"] {
  font-weight: 600; transition: transform .18s var(--sch-ease), box-shadow .25s var(--sch-ease), background-color .2s,
  border-color .2s, color .2s; }
[data-testid="stBaseButton-primary"]:not(:disabled):hover, [data-testid="stBaseButton-secondary"]:not(:disabled):hover,
[data-testid="stBaseLinkButton-primary"]:hover, [data-testid="stBaseLinkButton-secondary"]:hover,
[data-testid="stBaseButton-primaryFormSubmit"]:not(:disabled):hover,
[data-testid="stBaseButton-secondaryFormSubmit"]:not(:disabled):hover {
  transform: translateY(-1px); box-shadow: 0 10px 18px -12px var(--sch-shadow); }
/* Calls to action in Dandelion with navy text, as on the brand site */
[data-testid="stBaseButton-primary"]:not(:disabled), [data-testid="stBaseLinkButton-primary"],
[data-testid="stBaseButton-primaryFormSubmit"]:not(:disabled) {
  background-color: #FFD82B; border-color: #FFD82B; color: #001E5F; }
[data-testid="stBaseButton-primary"]:not(:disabled):hover, [data-testid="stBaseLinkButton-primary"]:hover,
[data-testid="stBaseButton-primaryFormSubmit"]:not(:disabled):hover {
  background-color: #FFC200; border-color: #FFC200; color: #001E5F; }
[data-testid="stBaseButton-primary"]:not(:disabled) *, [data-testid="stBaseLinkButton-primary"] *,
[data-testid="stBaseButton-primaryFormSubmit"]:not(:disabled) * { color: #001E5F; }
[class*="st-key-example-"] button { justify-content: flex-start; min-height: 3.4rem; text-align: left;
  border-left: 3px solid #FFD82B; }
[class*="st-key-example-"] button p { text-align: left; }
[data-testid="stExpander"] details { border-radius: 4px; transition: border-color .2s; }
[data-testid="stExpander"] details:hover { border-color: light-dark(#B5C0D6, #3A4E86); }
[data-testid="stExpander"] summary p { font-weight: 600; }
[data-testid="stMetricValue"] { font-family: var(--sch-serif); font-weight: 600; color: var(--sch-heading); }
[data-testid="stMetricLabel"] p { font-weight: 600; color: var(--sch-muted); }
[data-testid="stChatMessage"] { animation: sch-rise .45s var(--sch-ease) backwards; }
[data-testid="stChatMessageAvatarCustom"] { background-color: #001E5F; box-shadow: inset 0 -3px 0 #FFD82B; }
[data-testid="stChatMessageAvatarCustom"] [data-testid="stIconMaterial"] { color: #FFD82B; }
/* the student's own messages get the reverse: Dandelion with a navy icon */
[data-testid="stChatMessage"]:has([aria-label="Chat message from user"]) [data-testid="stChatMessageAvatarCustom"] {
  background-color: #FFD82B; box-shadow: inset 0 -3px 0 #001E5F; }
[data-testid="stChatMessage"]:has([aria-label="Chat message from user"])
  [data-testid="stChatMessageAvatarCustom"] [data-testid="stIconMaterial"] { color: #001E5F; }
/* Chart text in the theme's text colors (Vega draws SVG; CSS outranks its fill attributes) */
[data-testid="stVegaLiteChart"] .role-axis-label text, [data-testid="stVegaLiteChart"] .role-legend-label text,
[data-testid="stVegaLiteChart"] .mark-text.role-mark text { fill: var(--sch-muted); }
[data-testid="stToast"] { border-left: 4px solid #FFD82B; }

.sch-foot { position: relative; margin-top: 3rem; padding-top: 1rem; border-top: 1px solid var(--sch-line);
  font-size: .78rem; line-height: 1.55; color: var(--sch-muted); }
.sch-foot::before { content: ""; position: absolute; top: -2px; left: 0; width: 3rem; height: 3px; background: #FFD82B; }

@media (prefers-reduced-motion: reduce) {
  .stApp *, .stApp *::before, .stApp *::after { animation: none !important; transition: none !important; }
  .sch-hero::after { display: none; }  /* the sheen rests on the banner unless it sweeps */
}
</style>
"""


def esc(text) -> str:
    return html.escape(str(text if text is not None else ""))


def icon(name: str) -> str:
    """A Material Symbols icon (the font Streamlit already loads) for custom HTML."""
    return f'<span class="sch-icon" aria-hidden="true">{esc(name)}</span>'


@cache
def data_uri(path: Path) -> str:
    kind = "image/png" if path.suffix == ".png" else "image/jpeg"
    return f"data:{kind};base64,{base64.b64encode(path.read_bytes()).decode()}"


def hero(kicker: str, title: str, subtitle: str, stats: list[tuple[str, str]] = (), live: bool = False) -> str:
    """The page banner. A live one is redrawn when its numbers change, so only the numbers animate in again."""
    cells = "".join(f'<div class="sch-stat" style="--i:{i}"><b>{esc(v)}</b><span>{esc(k)}</span></div>'
                    for i, (k, v) in enumerate(stats))
    return (f'<section class="sch-hero{" live" if live else ""}"><div class="sch-eyebrow"><span>Simon Career Hub</span>'
            f'<i aria-hidden="true"></i>'
            f'<span><span class="sch-sr">: </span>{esc(kicker)}</span></div>'
            f'<h1>{esc(title)}</h1><p>{esc(subtitle)}</p>'
            + (f'<div class="sch-stats">{cells}</div>' if cells else "")
            + '<div class="sch-bands" aria-hidden="true"><i></i><i></i><i></i></div></section>')


def label(text: str) -> str:
    """An eyebrow label, for chart titles and small sections."""
    return f'<div class="sch-label">{esc(text)}</div>'


def brief_header(title: str) -> str:
    return (f'<div class="sch-brief"><span class="tag">{icon("auto_awesome")}AI brief</span>'
            f'<h4>{esc(title)}</h4></div>')


def sidebar(inbox: str, employers: int, chat_model: str, fast_model: str, host: str) -> str:
    def section(title: str, body: str) -> str:
        return f'<div class="sch-side-sec"><div class="sch-side-label">{esc(title)}</div>{body}</div>'

    def items(rows: list[tuple[str, str]]) -> str:
        return '<ul class="sch-side-list">' + "".join(f"<li>{icon(name)}<span>{esc(text)}</span></li>"
                                                      for name, text in rows) + "</ul>"

    sources = [("work", f"{employers} employers' job boards (Greenhouse, Lever, Ashby, Amazon), refreshed every 6 hours"),
               ("account_balance", "USCIS H-1B Employer Data Hub, FY2019–FY2022"),
               ("gavel", "Federal Register rules and notices"),
               ("newspaper", "Google News on OPT, CPT, H-1B and F-1 visas")]
    models = [("forum", f"{chat_model}: Career Copilot, visa brief"),
              ("bolt", f"{fast_model}: email router, jobs brief, sponsorship check")]
    return ('<div class="sch-side"><div class="sch-side-brand"><div class="eyebrow">CIS438 · MBA recruiting</div>'
            '<div class="name">Simon Career Hub</div><div class="sch-bands" aria-hidden="true"><i></i><i></i><i></i></div>'
            '<p>The week\'s MBA jobs, sponsorship insights and an AI copilot, in one place.</p></div>'
            + section("Tracker inbox", f'<div class="sch-side-text">{esc(inbox)}</div>')
            + section("Data sources", items(sources))
            + section(f"AI models · {host}", items(models))
            + creator_card()
            + '<div class="sch-side-note">A CIS438 student project. Not affiliated with or endorsed by the University '
              'of Rochester or Simon Business School. The demo inbox is made up.</div></div>')


def creator_card() -> str:
    photo = ASSETS / "creator.jpg"
    if not photo.exists():
        return ""
    name, line, link = CREATOR["name"], CREATOR["line"], CREATOR["link"]
    who, what = (name, line) if name else ("CIS438 capstone", "Simon Business School")
    more = f'<a href="{esc(link)}" target="_blank">LinkedIn ↗</a>' if link else ""
    return (f'<div class="sch-creator"><img src="{data_uri(photo)}" alt="Photo of the app\'s creator">'
            f'<div><div class="sch-side-label">Built by</div><div class="who">{esc(who)}</div>'
            f'<div class="what">{esc(what)}</div>{more}</div></div>')


def chip(text: str, tone: str = "", tip: str = "") -> str:
    hover = f' title="{esc(tip)}"' if tip else ""
    return f'<span class="sch-chip {tone}"{hover}>{esc(text)}</span>'


def ago(when) -> str:
    """'3h ago', '2d ago' or 'Nov 4'."""
    if when is None or pd.isna(when):
        return ""
    when = pd.Timestamp(when)
    when = when.tz_localize("UTC") if when.tzinfo is None else when
    delta = datetime.now(timezone.utc) - when.to_pydatetime()
    if delta.days >= 14:
        local = when.tz_convert("America/New_York")
        return f"{local:%b} {local.day}"
    if delta.days >= 1:
        return f"{delta.days}d ago"
    hours = int(delta.total_seconds() // 3600)
    return f"{hours}h ago" if hours >= 1 else "just now"


def visa_chip(state: str, verdict: str, approvals: int, quote: str = "", note: str = "") -> str:
    """A posting's sponsorship status; hovering shows why, in the posting's own words when it has some."""
    tip = explain(state, verdict, approvals, note) + (f" The posting says: “{quote}”" if quote else "")
    return chip(visa_label(state, approvals), STATUSES.get(state, ("", "gray"))[1], tip)


def visa_words(quote: str, note: str) -> str:
    """For tables: the posting's sentence about visas or, if it has none, what the employer's other postings say."""
    return quote or (f"(Doesn't say; {note}.)" if note else "")


def short_location(location: str) -> str:
    """'Bellevue, WA, United States; New York, NY; Austin, TX +2 more' -> 'Bellevue, WA +4 more'."""
    location = location or ""
    more = re.search(r"\s*\+(\d+) more$", location)
    extra = int(more.group(1)) if more else 0
    places = [p.strip() for p in re.split(r";|\s\|\s", location[:more.start()] if more else location) if p.strip()]
    if not places:
        return location
    first = re.sub(r",\s*(United States|USA|US)$", "", places[0])
    extra += len(places) - 1
    return first + (f" +{extra} more" if extra else "")


def escape_dollars(text: str) -> str:
    """Streamlit renders $...$ as LaTeX, which garbles answers with two prices on a line."""
    return (text or "").replace("$", r"\$")


def supported(element, **options) -> dict:
    """Only the options this Streamlit version has (the class server runs 1.57, Community Cloud the latest)."""
    parameters = inspect.signature(element).parameters
    return {name: value for name, value in options.items() if name in parameters}


# System fonts for charts: Vega sizes axis labels when it draws, and the theme's web font (Inter) may not have
# loaded yet, which clips labels once it swaps in.
CHART_FONT = "'Segoe UI', -apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif"


def show_chart(chart) -> None:
    """An Altair chart at full width, on old and new Streamlit versions. Marks take their colors from the
    theme's chartCategoricalColors, so they suit the light and the dark theme."""
    import streamlit as st
    chart = chart.configure(font=CHART_FONT).configure_view(stroke=None)
    st.altair_chart(chart, **(supported(st.altair_chart, width="stretch") or {"use_container_width": True}))


FOOTER = ('<div class="sch-foot">Simon Career Hub is a CIS438 student project, not an official University of '
          'Rochester or Simon Business School service. Jobs come from employers\' public job boards; H-1B records '
          'from USCIS; news from Google News and the Federal Register. Visa information is general, not legal '
          'advice: check with your international student office before acting.</div>')
