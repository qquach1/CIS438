"""Shared look and helpers: the theme's CSS, page headers, stat tiles, cards, badges and formatting functions.
It imports only the standard library (pandas and the sponsorship rules load on first use), so the title page can
show before the heavier modules have loaded."""
import base64
import hashlib
import html
import inspect
import re
from datetime import datetime, timezone
from functools import cache
from pathlib import Path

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
# The coffee-chat board, in the application board's colors: gray to blue to gold to green
NETWORK_COLORS = {"To reach out": "#8A94AD", "Reached out": "#0066FD", "In touch": "#66A2FF", "Chatted": "#FFC200",
                  "Referred": "#1FA971"}
NETWORK_ICONS = {"To reach out": "person_add", "Reached out": "send", "In touch": "forum", "Chatted": "coffee",
                 "Referred": "handshake"}
FUNCTION_ORDER = ["Product", "Strategy & Ops", "Corp Dev & Finance", "Consulting", "Marketing",
                  "Biz Dev & Partnerships", "General Management", "Operations", "Analytics", "Other MBA role"]
TONES = ["blue", "amber", "green", "violet", "red", "navy"]  # tinted tiles: company avatars and stat icons

# The layout follows a SaaS dashboard (Lovable's "Hybrid Desk Booking" template): a light sidebar with the page
# list, a page header, stat tiles with tinted icons, and white cards with soft borders. The colors are the
# University of Rochester's: Navy, Dandelion Yellow for calls to action and Meliora Blue for interaction.
# Streamlit sets `color-scheme` on .stApp to the active theme, so light-dark() picks each color for the light or
# the dark theme.
CSS = """
<style>
@import url("https://fonts.googleapis.com/css2?family=Source+Serif+4:ital,opsz,wght@0,8..60,400..900;1,8..60,400..900&display=swap");
.stApp {
  --sch-serif: "Source Serif 4", "Source Serif Pro", Georgia, "Times New Roman", serif;
  --sch-navy: #001E5F; --sch-yellow: #FFD82B; --sch-gold: #FFC200;
  --sch-ink: light-dark(#1A2236, #E6EAF2);
  --sch-heading: light-dark(#0E1A3A, #F4F6FB);
  --sch-muted: light-dark(#5A6680, #9AA7C2);
  --sch-faint: light-dark(#8792AA, #6E7A96);
  --sch-surface: light-dark(#FFFFFF, #0F172A);
  --sch-panel: light-dark(#F5F7FB, #131C31);
  --sch-hover: light-dark(#EEF2F8, rgba(255, 255, 255, .05));
  --sch-line: light-dark(#E3E8F0, #1F2A40);
  --sch-line-strong: light-dark(#CDD5E2, #2D3B5A);
  --sch-accent: light-dark(#021BC3, #7DB0FF);
  --sch-shadow-sm: 0 1px 2px light-dark(rgba(16, 24, 40, .06), rgba(0, 0, 0, .35));
  --sch-shadow-md: 0 14px 28px -16px light-dark(rgba(16, 24, 40, .24), rgba(0, 0, 0, .75)),
                   0 2px 6px -2px light-dark(rgba(16, 24, 40, .06), rgba(0, 0, 0, .3));
  --sch-ease: cubic-bezier(.22, .8, .24, 1);
}
.stApp ::selection { background: #FFE95F; color: #001E5F; }

/* ================================================================ type
   The University of Rochester's brand fonts: Inter for text, and Ivy Presto for Heading 1 and 2 only. Ivy Presto
   isn't free, so those two levels use Source Serif 4, then Georgia, the brand guide's fallback. Code is set in
   JetBrains Mono (config.toml), and typeset() gives custom text real quotes, apostrophes and ellipses. */
.stApp { -webkit-font-smoothing: antialiased; -moz-osx-font-smoothing: grayscale; font-kerning: normal;
  font-optical-sizing: auto; }
.stApp p, .stApp li { text-wrap: pretty; }
.stApp h1, .stApp h2, .stApp h3, .stApp h4 { text-wrap: balance; }

@keyframes sch-rise { from { opacity: 0; transform: translateY(10px); } to { opacity: 1; transform: none; } }
@keyframes sch-fade { from { opacity: 0; } to { opacity: 1; } }
@keyframes sch-pop { from { opacity: 0; transform: scale(.6); } to { opacity: 1; transform: none; } }
@keyframes sch-pulse { 0% { box-shadow: 0 0 0 0 currentColor; } 70%, 100% { box-shadow: 0 0 0 .38rem transparent; } }
@keyframes sch-mark { from { background-size: 0% .34em; } }
@keyframes sch-spin { to { transform: rotate(360deg); } }
.sch-icon { display: inline-block; font-family: "Material Symbols Rounded"; font-weight: normal; font-style: normal;
  font-size: 1.1em; line-height: 1; letter-spacing: normal; text-transform: none; white-space: nowrap;
  vertical-align: -.18em; direction: ltr; font-feature-settings: "liga"; -webkit-font-smoothing: antialiased; }
.sch-sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }

/* ================================================================ app frame */
/* Streamlit's top bar keeps only its menu: the page header below is the visible title bar */
.stApp header[data-testid="stHeader"] { background: transparent; border: 0; box-shadow: none; pointer-events: none; }
.stApp header[data-testid="stHeader"] button, .stApp header[data-testid="stHeader"] a,
.stApp header[data-testid="stHeader"] [role="button"] { pointer-events: auto; }
.stApp [data-testid="stDecoration"] { display: none; }
.stApp [data-testid="stMainBlockContainer"] { padding: 1.4rem 2.25rem 3rem; }

/* ================================================================ sidebar */
.stApp [data-testid="stSidebarHeader"] { height: auto; min-height: 3.75rem; padding: 1.15rem 1rem .7rem 1.25rem;
  align-items: center; }
.stApp [data-testid="stSidebarHeader"] > :first-child { display: grid; grid-template-columns: auto 1fr;
  column-gap: .6rem; align-items: center; flex: 1; min-width: 0; white-space: nowrap; }
.stApp button[data-testid="stLogoLink"] { padding: 0; border: 0; background: none; color: inherit; font: inherit;
  text-align: left; cursor: pointer; }
.stApp [data-testid="stSidebarLogo"] { grid-column: 1; grid-row: 1 / span 2; width: 2.6rem; height: 2.6rem;
  max-width: none; margin: 0; object-fit: contain; border-radius: 50%; background: #FFFFFF;
  box-shadow: 0 0 0 1px var(--sch-line), 0 6px 14px -8px rgba(0, 30, 95, .55); }
.stApp [data-testid="stSidebarHeader"] > :first-child::before { content: "Simon Career Hub"; grid-column: 2;
  grid-row: 1; align-self: end; font-family: var(--sch-serif); font-size: .95rem; font-weight: 700;
  letter-spacing: -.01em; line-height: 1.15; color: var(--sch-heading); }
.stApp [data-testid="stSidebarHeader"] > :first-child::after { content: "MBA recruiting · CIS438"; grid-column: 2;
  grid-row: 2; align-self: start; font-size: .74rem; line-height: 1.35; color: var(--sch-muted); }
.stApp [data-testid="stSidebarNavItems"] { padding: 0 .85rem; }
.stApp [data-testid="stNavSectionHeader"] { margin: .8rem 0 .15rem; padding: 0 .65rem; }
.stApp [data-testid="stNavSectionHeader"] p { font-size: .68rem; font-weight: 700; letter-spacing: .09em;
  text-transform: uppercase; color: var(--sch-faint); }
.stApp [data-testid="stNavSectionHeader"] [data-testid="stIconMaterial"] { color: var(--sch-faint); }
.stApp a[data-testid="stSidebarNavLink"] { gap: .75rem; margin: .12rem 0; padding: .5rem .7rem; border-radius: 9px;
  transition: background-color .2s, box-shadow .2s; }
.stApp a[data-testid="stSidebarNavLink"] span { font-size: .9rem; font-weight: 500; color: var(--sch-muted); }
.stApp a[data-testid="stSidebarNavLink"] [data-testid="stIconMaterial"] { font-size: 1.25rem; color: var(--sch-faint); }
.stApp a[data-testid="stSidebarNavLink"]:hover { background: var(--sch-hover); }
.stApp a[data-testid="stSidebarNavLink"]:hover span { color: var(--sch-heading); }
.stApp a[data-testid="stSidebarNavLink"][aria-current="page"] { background: light-dark(#FFF6D2, rgba(255, 216, 43, .12));
  box-shadow: inset 0 0 0 1px light-dark(#F8E39A, rgba(255, 216, 43, .22)); }
.stApp a[data-testid="stSidebarNavLink"][aria-current="page"] span { font-weight: 650;
  color: light-dark(#001E5F, #FFE57A); }
.stApp a[data-testid="stSidebarNavLink"][aria-current="page"] [data-testid="stIconMaterial"] {
  color: light-dark(#B98A00, #FFD82B); }
.stApp [data-testid="stSidebarNavSeparator"] { margin: .8rem 1.6rem .2rem; border-bottom: 1px solid var(--sch-line); }
.stApp [data-testid="stSidebarUserContent"] { padding: .5rem 1rem 1.5rem; }
.sch-side { display: flex; flex-direction: column; gap: .7rem; animation: sch-fade .5s var(--sch-ease); }
.sch-ws { display: flex; align-items: center; gap: .7rem; padding: .7rem .75rem; border-radius: 12px;
  background: var(--sch-surface); border: 1px solid var(--sch-line); box-shadow: var(--sch-shadow-sm); }
.sch-ws .ic { flex: none; display: grid; place-items: center; width: 2.2rem; height: 2.2rem; border-radius: 9px; }
.sch-ws .ic .sch-icon { font-size: 1.2rem; vertical-align: 0; }
.sch-ws .k, .sch-creator .k, .sch-about .lab { font-size: .64rem; font-weight: 700; letter-spacing: .09em;
  text-transform: uppercase; color: var(--sch-faint); }
.sch-ws .v { font-size: .86rem; font-weight: 650; line-height: 1.25; color: var(--sch-heading); }
.sch-ws .s { font-size: .74rem; line-height: 1.3; color: var(--sch-muted); overflow-wrap: anywhere; }
.sch-ws .dot { flex: none; margin-left: auto; width: .5rem; height: .5rem; border-radius: 50%; color: #12B76A;
  background: currentColor; animation: sch-pulse 2.2s infinite; }
.sch-about { border-radius: 12px; border: 1px solid var(--sch-line); background: var(--sch-surface); }
.sch-about summary { display: flex; align-items: center; gap: .5rem; padding: .6rem .75rem; cursor: pointer;
  list-style: none; font-size: .84rem; font-weight: 600; color: var(--sch-heading); }
.sch-about summary::-webkit-details-marker { display: none; }
.sch-about summary .sch-icon { color: var(--sch-accent); }
.sch-about summary::after { content: "expand_more"; margin-left: auto; font-family: "Material Symbols Rounded";
  font-size: 1.15rem; font-weight: normal; font-feature-settings: "liga"; color: var(--sch-faint);
  transition: transform .25s var(--sch-ease); }
.sch-about[open] summary::after { transform: rotate(180deg); }
.sch-about .body { padding: 0 .8rem .6rem; }
.sch-about .lab { margin: .35rem 0 .35rem; }
.sch-side-list { list-style: none; margin: 0; padding: 0; }
.sch-side-list li { display: flex; gap: .5rem; margin: 0 0 .4rem; padding: 0; font-size: .78rem; line-height: 1.4;
  color: var(--sch-muted); }
.sch-side-list .sch-icon { flex: none; margin-top: .05rem; font-size: 1rem; color: var(--sch-accent); }
.sch-creator { display: flex; align-items: center; gap: .75rem; padding: .7rem .75rem; border-radius: 12px;
  background: var(--sch-panel); border: 1px solid var(--sch-line); }
.sch-creator img { flex: none; width: 2.5rem; height: 2.5rem; border-radius: 50%; object-fit: cover;
  box-shadow: 0 0 0 2px var(--sch-surface), 0 0 0 3.5px #FFD82B; }
.sch-creator .who { font-size: .86rem; font-weight: 650; line-height: 1.25; color: var(--sch-heading); }
.sch-creator .what { font-size: .74rem; line-height: 1.3; color: var(--sch-muted); }
.sch-creator a { font-size: .74rem; font-weight: 600; color: var(--sch-accent); text-decoration: none; }
.sch-creator a:hover { text-decoration: underline; }
.sch-side-note { padding: 0 .2rem; font-size: .7rem; line-height: 1.5; color: var(--sch-faint); }

/* ================================================================ page header */
.sch-top { display: flex; align-items: flex-end; justify-content: space-between; gap: .75rem 1.5rem; flex-wrap: wrap;
  margin: 0 -2.25rem; padding: 0 10rem 1.1rem 2.25rem; border-bottom: 1px solid var(--sch-line);
  animation: sch-fade .45s var(--sch-ease); }
.stApp .sch-top h1 { margin: 0; padding: 0; font-family: var(--sch-serif);
  font-size: clamp(1.75rem, 1.2rem + 1.1vw, 2.2rem); font-weight: 700; letter-spacing: -.012em; line-height: 1.12;
  color: var(--sch-heading); }
.sch-top p { margin: .25rem 0 0; max-width: 46rem; font-size: .9rem; line-height: 1.45; color: var(--sch-muted); }
/* with the sidebar closed, Streamlit's open-sidebar button sits where the title starts */
/* a collapsed sidebar puts the logo and the expand button over the top left */
.stApp:has(section[data-testid="stSidebar"][data-collapsed="true"]) .sch-top,
.stApp:has(section[data-testid="stSidebar"][aria-expanded="false"]) .sch-top { padding-left: 7rem; }
.sch-pill { display: inline-flex; align-items: center; gap: .45rem; padding: .32rem .75rem; border-radius: 999px;
  font-size: .78rem; font-weight: 600; white-space: nowrap; border: 1px solid transparent; }
.sch-pill .sch-icon { font-size: 1rem; vertical-align: 0; }
.sch-pill .dot { width: .5rem; height: .5rem; border-radius: 50%; background: currentColor;
  animation: sch-pulse 2s infinite; }
.sch-pill .spin { animation: sch-spin 1.1s linear infinite; }
.sch-pill.green { background: light-dark(#ECFDF3, rgba(18, 183, 106, .12)); color: light-dark(#067647, #75E0A7);
  border-color: light-dark(#ABEFC6, rgba(18, 183, 106, .3)); }
.sch-pill.amber { background: light-dark(#FFFAEB, rgba(255, 216, 43, .12)); color: light-dark(#93370D, #FEDF89);
  border-color: light-dark(#FEDF89, rgba(255, 216, 43, .3)); }
.sch-pill.blue { background: light-dark(#EFF4FF, rgba(94, 157, 255, .12)); color: light-dark(#1E3A8A, #A9C8FF);
  border-color: light-dark(#C7D7FE, rgba(94, 157, 255, .3)); }

/* ================================================================ hero card */
.sch-hero { position: relative; overflow: hidden; isolation: isolate; display: flex; align-items: center;
  justify-content: space-between; gap: 1.25rem 2rem; flex-wrap: wrap; margin: 1.4rem 0 0; padding: 1.6rem 1.9rem;
  border-radius: 16px; background: var(--sch-surface); border: 1px solid var(--sch-line);
  box-shadow: var(--sch-shadow-sm); animation: sch-rise .55s var(--sch-ease) backwards; }
.sch-hero::before { content: ""; position: absolute; inset: 0; z-index: -1; pointer-events: none;
  background: radial-gradient(36rem 16rem at 100% -10%, light-dark(rgba(0, 102, 253, .10), rgba(0, 102, 253, .22)), transparent 70%),
              radial-gradient(26rem 12rem at -5% 130%, light-dark(rgba(255, 216, 43, .24), rgba(255, 216, 43, .10)), transparent 70%); }
.sch-hero > div:first-child { flex: 1 1 26rem; min-width: 0; }
.sch-hero .side { flex: none; }
.sch-hero .kick { display: inline-flex; align-items: center; gap: .45rem; font-size: .7rem; font-weight: 700;
  letter-spacing: .1em; text-transform: uppercase; color: var(--sch-muted); }
.sch-hero .kick .sch-icon { color: var(--sch-accent); }
.stApp .sch-hero h2 { margin: .5rem 0 .6rem; padding: 0; font-family: var(--sch-serif);
  font-size: clamp(1.85rem, 1.3rem + 1.2vw, 2.45rem); font-weight: 700; letter-spacing: -.015em; line-height: 1.1;
  color: var(--sch-heading); }
.sch-hero h2 b { padding: 0 .08em; font-style: italic; font-weight: 700; font-variant-numeric: lining-nums;
  background: linear-gradient(light-dark(#FFE45C, rgba(255, 216, 43, .45)), light-dark(#FFE45C, rgba(255, 216, 43, .45)))
              no-repeat 0 88% / 100% .34em;
  animation: sch-mark 1s .35s var(--sch-ease) backwards; }
.sch-hero .meta { display: flex; flex-wrap: wrap; gap: .35rem 1.1rem; font-size: .86rem; color: var(--sch-muted); }
.sch-hero .meta span { display: inline-flex; align-items: center; gap: .35rem; }
.sch-hero .side { display: flex; flex-direction: column; align-items: flex-end; gap: .55rem; }
.sch-hero .side .cap { font-size: .8rem; color: var(--sch-muted); text-align: right; }
.sch-avatars { display: flex; align-items: center; padding-left: .55rem; }
.sch-av { display: grid; place-items: center; width: 2.5rem; height: 2.5rem; margin-left: -.55rem; border-radius: 50%;
  font-size: .78rem; font-weight: 750; letter-spacing: .02em; box-shadow: 0 0 0 2.5px var(--sch-surface);
  animation: sch-pop .45s var(--sch-ease) backwards; animation-delay: calc(.3s + var(--i, 0) * 60ms); }
.sch-av.more { background: var(--sch-panel); color: var(--sch-muted); }

/* tinted tiles, chips' cousins: company avatars and stat icons */
.t-blue { background: light-dark(#EAF1FF, rgba(94, 157, 255, .16)); color: light-dark(#0050D0, #9CC2FF); }
.t-amber { background: light-dark(#FFF4CC, rgba(255, 216, 43, .16)); color: light-dark(#8A6500, #FFE066); }
.t-green { background: light-dark(#E4F6EC, rgba(52, 199, 120, .16)); color: light-dark(#0E7A49, #86E0B0); }
.t-violet { background: light-dark(#F0EBFF, rgba(150, 120, 255, .18)); color: light-dark(#5537D0, #C9B8FF); }
.t-red { background: light-dark(#FDECEC, rgba(255, 99, 99, .16)); color: light-dark(#B42323, #FFA3A3); }
.t-navy { background: light-dark(#E6EBF6, rgba(255, 255, 255, .08)); color: light-dark(#001E5F, #DCE5FA); }

/* ================================================================ stat tiles */
.sch-kpis { display: grid; grid-template-columns: repeat(var(--n, 4), minmax(0, 1fr)); gap: 1rem;
  margin: 1rem 0 .4rem; }
.sch-kpis.n3 { --n: 3; }
.sch-kpis.n6 { --n: 6; gap: .85rem; }
.sch-kpis.n6 .sch-kpi { padding: 1rem 1rem 1.05rem; }
@media (max-width: 1360px) { .sch-kpis.n6 { --n: 3; } }
@media (max-width: 960px) { .sch-kpis { --n: 2; } }
@media (max-width: 640px) { .sch-kpis.n3, .sch-kpis.n6 { --n: 2; gap: .7rem; } }
.sch-kpi { position: relative; padding: 1.1rem 1.2rem 1.15rem; border-radius: 14px; background: var(--sch-surface);
  border: 1px solid var(--sch-line); box-shadow: var(--sch-shadow-sm);
  transition: transform .25s var(--sch-ease), box-shadow .25s var(--sch-ease), border-color .25s;
  animation: sch-rise .5s var(--sch-ease) backwards; animation-delay: calc(.08s + var(--i, 0) * 60ms); }
.sch-kpi:hover { transform: translateY(-2px); border-color: var(--sch-line-strong); box-shadow: var(--sch-shadow-md); }
.sch-kpi .ic { display: grid; place-items: center; width: 2.5rem; height: 2.5rem; border-radius: 11px; }
.sch-kpi .ic .sch-icon { font-size: 1.35rem; vertical-align: 0; }
.sch-kpi .v { margin-top: .9rem; font-size: 2rem; font-weight: 700; letter-spacing: -.035em; line-height: 1;
  color: var(--sch-heading); font-variant-numeric: tabular-nums lining-nums; }
.sch-kpi .l { margin-top: .3rem; font-size: .86rem; font-weight: 600; color: var(--sch-ink); }
.sch-kpi .s { margin-top: .15rem; font-size: .76rem; line-height: 1.35; color: var(--sch-muted); }
.sch-kpis.live .sch-kpi { animation: none; }

/* ================================================================ cards: st.container(border=True, key="card-...") */
.stApp [class*="st-key-card"], .stApp [class*="st-key-pick-"] { background: var(--sch-surface); border-radius: 14px;
  border-color: var(--sch-line); padding: 1.1rem 1.2rem 1.2rem; box-shadow: var(--sch-shadow-sm);
  animation: sch-rise .5s var(--sch-ease) backwards; }
.sch-label { display: flex; align-items: center; gap: .45rem; font-size: .95rem; font-weight: 700;
  letter-spacing: -.005em; color: var(--sch-heading); }
.sch-label .sch-icon { font-size: 1.15rem; color: var(--sch-accent); }
.sch-sub { margin-top: .1rem; font-size: .8rem; line-height: 1.4; color: var(--sch-muted); }
.stApp [data-testid="stHeading"] h3 { padding-top: 1rem; font-size: 1.15rem; font-weight: 750; letter-spacing: -.015em;
  color: var(--sch-heading); }

/* a row of cards of equal height: st.container(key="row...") around st.columns of cards */
[class*="st-key-row"] [data-testid="stColumn"] { display: flex; flex-direction: column; }
[class*="st-key-row"] [data-testid="stColumn"] > [data-testid="stVerticalBlock"] { flex: 1; }
[class*="st-key-row"] [data-testid="stColumn"] > [data-testid="stVerticalBlock"] > * { flex: 1; }
[class*="st-key-row"] [class*="st-key-card"] { height: 100%; }
/* job picks: one card per job, the buttons along its bottom edge */
.stApp [class*="st-key-pick-"] { height: 100%; justify-content: space-between;
  transition: transform .25s var(--sch-ease), box-shadow .25s var(--sch-ease), border-color .25s; }
.stApp [class*="st-key-pick-"]:hover { transform: translateY(-3px); border-color: light-dark(#B9C6E4, #33456E);
  box-shadow: var(--sch-shadow-md); }
.sch-job { animation: sch-fade .5s var(--sch-ease) backwards; animation-delay: calc(var(--i, 0) * 70ms); }
.sch-job .head { display: flex; align-items: center; gap: .7rem; }
.sch-job .logo { flex: none; display: grid; place-items: center; width: 2.5rem; height: 2.5rem; border-radius: 11px;
  font-size: .9rem; font-weight: 800; }
.sch-job .co { font-size: .9rem; font-weight: 650; line-height: 1.25; color: var(--sch-heading); }
.sch-job .ind { font-size: .76rem; line-height: 1.3; color: var(--sch-muted); }
.sch-job .fit { flex: none; margin-left: auto; padding: .18rem .55rem; border-radius: 999px; font-size: .72rem;
  font-weight: 700; color: var(--sch-ink); background: var(--sch-panel); border: 1px solid var(--sch-line); }
.sch-job .ti { margin: .85rem 0 .4rem; font-size: 1.02rem; font-weight: 650; line-height: 1.35; color: var(--sch-heading);
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.sch-job .meta { display: flex; flex-wrap: wrap; gap: .3rem .9rem; font-size: .8rem; color: var(--sch-muted); }
.sch-job .meta span { display: inline-flex; align-items: center; gap: .3rem; max-width: 100%; white-space: nowrap;
  overflow: hidden; text-overflow: ellipsis; }
.sch-job .says { margin-top: .6rem; padding: .45rem .6rem; border-radius: 8px; background: var(--sch-panel);
  font-size: .75rem; line-height: 1.4; color: var(--sch-muted); display: -webkit-box; -webkit-line-clamp: 3;
  -webkit-box-orient: vertical; overflow: hidden; }
.sch-job .says i { color: var(--sch-ink); }

/* chips */
.sch-chip { display: inline-flex; align-items: center; gap: .25rem; margin: .35rem .3rem 0 0; padding: .16rem .55rem;
  border-radius: 999px; font-size: .72rem; font-weight: 600; line-height: 1.4;
  background: light-dark(#EEF3FF, rgba(102, 162, 255, .14)); color: light-dark(#1D3C9A, #C4DAFF); }
.sch-chip.gold { background: light-dark(#FFF4CC, rgba(255, 216, 43, .14)); color: light-dark(#6B5000, #FFE95F); }
.sch-chip.green { background: light-dark(#E4F6EC, rgba(52, 199, 120, .14)); color: light-dark(#0B5E3A, #93E3B9); }
.sch-chip.violet { background: light-dark(#F0EBFF, rgba(150, 120, 255, .16)); color: light-dark(#4B2BB8, #CFC0FF); }
.sch-chip.red { background: light-dark(#FDECEC, rgba(255, 99, 99, .14)); color: light-dark(#9B1C1C, #FFB8B8); }
.sch-chip.gray { background: light-dark(#F1F4F9, rgba(255, 255, 255, .07)); color: light-dark(#475273, #B4BED8); }

/* generic cards in a grid (International Hub basics) */
.sch-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 1rem; }
.sch-grid.four { grid-template-columns: repeat(4, minmax(0, 1fr)); }
@media (max-width: 1100px) { .sch-grid.four { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 640px) { .sch-grid, .sch-grid.four { grid-template-columns: 1fr; } }
.sch-card { position: relative; box-sizing: border-box; height: 100%; padding: 1.1rem 1.2rem 1.15rem; border-radius: 14px;
  background: var(--sch-surface); border: 1px solid var(--sch-line); box-shadow: var(--sch-shadow-sm);
  transition: transform .25s var(--sch-ease), box-shadow .25s var(--sch-ease), border-color .25s;
  animation: sch-rise .5s var(--sch-ease) backwards; animation-delay: calc(var(--i, 0) * 60ms); }
.sch-card:hover { transform: translateY(-2px); border-color: var(--sch-line-strong); box-shadow: var(--sch-shadow-md); }
.sch-card .tile { display: inline-grid; place-items: center; min-width: 2.5rem; height: 2.5rem; padding: 0 .65rem;
  border-radius: 11px; font-size: .82rem; font-weight: 800; }
.sch-card .ti { margin: .75rem 0 .35rem; font-size: 1rem; font-weight: 700; line-height: 1.3; color: var(--sch-heading); }
.sch-card .meta { font-size: .82rem; line-height: 1.5; color: var(--sch-muted); }
.sch-card .meta + .meta { margin-top: .45rem; }
.sch-card .meta b { color: var(--sch-ink); }

/* ================================================================ AI briefs: st.container(key="brief_...") */
.stApp [class*="st-key-brief"] { margin-top: .4rem; padding: 1.15rem 1.35rem .5rem; border-radius: 14px;
  border: 1px solid transparent; box-shadow: var(--sch-shadow-sm);
  background: linear-gradient(var(--sch-surface), var(--sch-surface)) padding-box,
              linear-gradient(115deg, light-dark(#A8C4FF, #3D6FD6), light-dark(#FFE27A, #8A7420) 55%,
                              light-dark(#E3E8F0, #1F2A40) 85%) border-box;
  animation: sch-rise .5s var(--sch-ease) backwards; }
.sch-brief { display: flex; flex-wrap: wrap; align-items: center; gap: .7rem; }
.sch-brief .tag { display: inline-flex; align-items: center; gap: .3rem; padding: .22rem .6rem; border-radius: 999px;
  font-size: .72rem; font-weight: 700; background: light-dark(#FFF4CC, rgba(255, 216, 43, .16));
  color: light-dark(#6B5000, #FFE066); }
.stApp .sch-brief h4 { margin: 0; padding: 0; font-family: var(--sch-serif); font-size: 1.3rem; font-weight: 700;
  letter-spacing: -.01em; line-height: 1.2; color: var(--sch-heading); }

/* ================================================================ interview prep: st.container(key="brief_prep") */
.sch-chip > .sch-icon { font-size: .95rem; }
.sch-prep-meta { display: flex; flex-wrap: wrap; gap: .25rem 1.1rem; margin-top: .5rem; font-size: .8rem;
  color: var(--sch-muted); }
.sch-prep-meta span { display: inline-flex; align-items: center; gap: .3rem; }
.sch-prep-meta .sch-icon { font-size: 1rem; color: var(--sch-accent); }
.sch-prep .h { display: flex; align-items: center; gap: .4rem; margin: .35rem 0 .45rem; font-size: .9rem;
  font-weight: 700; color: var(--sch-heading); }
.sch-prep .h ~ .h { margin-top: 1.15rem; }
.sch-prep .h .sch-icon { font-size: 1.15rem; color: var(--sch-accent); }
.sch-prep ul { margin: 0; padding-left: 1.1rem; }
.sch-prep li { margin: 0 0 .4rem; font-size: .86rem; line-height: 1.45; color: var(--sch-ink); }
.sch-prep .news a { font-weight: 600; }
.sch-prep .news li > div { margin-top: .1rem; color: var(--sch-muted); }
.sch-prep .src { margin-top: .3rem; font-size: .76rem; line-height: 1.4; color: var(--sch-muted); }
.sch-prep .none { margin: 0; font-size: .82rem; color: var(--sch-muted); }
.sch-prep .q { margin-bottom: .45rem; padding: .5rem .7rem; border-radius: 10px; background: var(--sch-panel);
  border: 1px solid var(--sch-line); }
.sch-prep .q b { display: block; font-size: .85rem; line-height: 1.4; color: var(--sch-heading); }
.sch-prep .q span { display: block; margin-top: .15rem; font-size: .8rem; line-height: 1.4; color: var(--sch-muted); }
.sch-prep .visa { padding: .65rem .8rem; border-radius: 10px; background: var(--sch-panel);
  border: 1px solid var(--sch-line); }
.sch-prep .visa .rec { display: flex; flex-wrap: wrap; align-items: center; gap: .2rem .5rem; font-size: .78rem;
  color: var(--sch-muted); }
.sch-prep .visa .rec .sch-chip { margin: 0; }
.sch-prep blockquote { margin: .6rem 0 .45rem; padding: .05rem 0 .05rem .75rem; border-left: 3px solid var(--sch-accent);
  font-size: .88rem; line-height: 1.5; font-style: italic; color: var(--sch-heading); }
.sch-prep .visa p { margin: 0; font-size: .82rem; line-height: 1.45; color: var(--sch-ink); }
.sch-prep .note { margin-top: .45rem; font-size: .74rem; line-height: 1.4; color: var(--sch-faint); }

/* ================================================================ application tracker */
.sch-col { display: flex; flex-direction: column; gap: .55rem; min-height: 8rem; padding: .55rem; border-radius: 14px;
  background: var(--sch-panel); border: 1px solid var(--sch-line); animation: sch-rise .45s var(--sch-ease) backwards;
  animation-delay: calc(var(--i, 0) * 50ms); }
.sch-col .head { display: flex; align-items: center; gap: .45rem; padding: .3rem .35rem .15rem; font-size: .84rem;
  font-weight: 700; color: var(--sch-heading); }
.sch-col .head .sch-icon { font-size: 1.1rem; color: var(--stage); }
.sch-col .head .n { margin-left: auto; min-width: 1.6rem; padding: .05rem .45rem; border-radius: 999px; text-align: center;
  font-size: .74rem; font-weight: 700; color: var(--sch-muted); background: var(--sch-surface);
  border: 1px solid var(--sch-line); }
.sch-col .none { padding: 1rem .5rem; border: 1px dashed var(--sch-line-strong); border-radius: 10px; text-align: center;
  font-size: .76rem; color: var(--sch-faint); }
.sch-app { position: relative; padding: .7rem .75rem .7rem .85rem; border-radius: 11px; font-size: .8rem;
  color: var(--sch-ink); background: var(--sch-surface); border: 1px solid var(--sch-line);
  box-shadow: var(--sch-shadow-sm); transition: transform .2s var(--sch-ease), box-shadow .2s var(--sch-ease);
  animation: sch-rise .45s var(--sch-ease) backwards; animation-delay: calc(var(--i, 0) * 45ms); }
.sch-app::before { content: ""; position: absolute; left: -1px; top: .75rem; bottom: .75rem; width: 3px;
  border-radius: 0 3px 3px 0; background: var(--stage); }
.sch-app:hover { transform: translateY(-2px); box-shadow: var(--sch-shadow-md); }
.sch-app .t { font-size: .88rem; font-weight: 700; line-height: 1.3; color: var(--sch-heading); }
.sch-app .r { margin-top: .1rem; line-height: 1.35; }
.sch-app .row { display: flex; align-items: center; gap: .3rem; margin-top: .45rem; font-size: .74rem;
  color: var(--sch-muted); }
.sch-app .next { display: flex; gap: .3rem; margin-top: .5rem; padding: .35rem .5rem; border-radius: 8px;
  background: var(--sch-panel); font-size: .74rem; line-height: 1.35; }
.sch-app .next .sch-icon { color: var(--sch-accent); }
.sch-tl { position: relative; padding-left: 1.5rem; }
.sch-tl::before { content: ""; position: absolute; left: .45rem; top: .6rem; bottom: .6rem; width: 2px; border-radius: 2px;
  background: var(--sch-line); }
.sch-ev { position: relative; margin-bottom: .75rem; padding: .7rem .9rem; border-radius: 11px;
  background: var(--sch-surface); border: 1px solid var(--sch-line); box-shadow: var(--sch-shadow-sm);
  animation: sch-rise .45s var(--sch-ease) backwards; animation-delay: calc(var(--i, 0) * 60ms); }
.sch-ev::before { content: ""; position: absolute; left: -1.38rem; top: .95rem; width: .7rem; height: .7rem;
  border-radius: 50%; background: var(--stage); box-shadow: 0 0 0 3px var(--sch-surface), 0 0 0 4px var(--sch-line); }
.sch-ev b { display: flex; align-items: center; gap: .35rem; font-size: .88rem; color: var(--sch-heading); }
.sch-ev b .sch-icon { color: var(--stage); }
.sch-ev .r { margin-top: .15rem; font-size: .84rem; color: var(--sch-ink); }
.sch-ev .when { margin-top: .25rem; font-size: .74rem; color: var(--sch-muted); }

/* ================================================================ networking */
/* "You know 2 people at Stripe": the brand's navy and yellow, so it stands out among a card's chips */
.sch-chip.net { background: light-dark(#001E5F, #FFD82B); color: light-dark(#FFFFFF, #001E5F); cursor: default; }
.sch-chip.net .sch-icon { font-size: .95rem; color: light-dark(#FFD82B, #001E5F); }
.sch-app .next.due { background: light-dark(#FFF4CC, rgba(255, 216, 43, .14)); color: light-dark(#6B5000, #FFE95F);
  font-weight: 600; }
.sch-app .next.due .sch-icon { color: inherit; }
.sch-col .more { padding: .2rem .35rem; font-size: .74rem; color: var(--sch-faint); }
.sch-firms { display: grid; grid-template-columns: repeat(auto-fill, minmax(15.5rem, 1fr)); gap: .75rem; }
.sch-firm { padding: .85rem .95rem .9rem; border-radius: 12px; background: var(--sch-surface);
  border: 1px solid var(--sch-line); box-shadow: var(--sch-shadow-sm); animation: sch-rise .45s var(--sch-ease) backwards;
  animation-delay: calc(var(--i, 0) * 40ms); }
.sch-firm .top { display: flex; align-items: center; gap: .65rem; }
.sch-firm .logo { flex: none; display: grid; place-items: center; width: 2.2rem; height: 2.2rem; border-radius: 10px;
  font-size: .8rem; font-weight: 800; }
.sch-firm .co { font-size: .9rem; font-weight: 650; line-height: 1.25; color: var(--sch-heading); }
.sch-firm .meta { font-size: .75rem; line-height: 1.35; color: var(--sch-muted); }
.sch-firm ul { margin: .6rem 0 0; padding: 0; list-style: none; }
.sch-firm li { margin: .2rem 0 0; font-size: .78rem; line-height: 1.4; color: var(--sch-ink); }
.sch-firm li span { color: var(--sch-muted); }
.sch-steps { margin: .4rem 0 0; padding-left: 1.2rem; font-size: .86rem; line-height: 1.55; color: var(--sch-ink); }
.sch-steps li { margin: .2rem 0; }
.sch-steps b { color: var(--sch-heading); }

/* ================================================================ International Hub */
.sch-rule { padding: .75rem .6rem; border-bottom: 1px solid var(--sch-line); border-radius: 10px;
  transition: background-color .2s; animation: sch-rise .45s var(--sch-ease) backwards;
  animation-delay: calc(var(--i, 0) * 40ms); }
.sch-rule:hover { background: var(--sch-hover); }
.sch-rule:last-child, .sch-news:last-child { border-bottom: 0; }
.sch-rule a { font-weight: 650; color: var(--sch-heading); text-decoration: none; }
.sch-rule a:hover { color: var(--sch-accent); }
.sch-rule .meta { margin-top: .25rem; font-size: .78rem; color: var(--sch-muted); }
.sch-scroll { max-height: 720px; overflow-y: auto; padding-right: .4rem; }
.sch-news { padding: .7rem .6rem; border-bottom: 1px solid var(--sch-line); border-radius: 10px; font-size: .9rem;
  transition: background-color .2s; }
.sch-news:hover { background: var(--sch-hover); }
.sch-news a { font-weight: 600; color: var(--sch-heading); text-decoration: none; }
.sch-news a:hover { color: var(--sch-accent); }
.sch-news .meta { margin-top: .2rem; font-size: .76rem; color: var(--sch-muted); }
.sch-note { margin-left: .4rem; font-size: .8rem; color: var(--sch-muted); }
.sch-callout { display: flex; align-items: flex-start; gap: .6rem; margin: 1rem 0 .3rem; padding: .7rem .9rem;
  border-radius: 12px; font-size: .84rem; line-height: 1.45; color: var(--sch-ink);
  background: light-dark(#F5F8FF, rgba(94, 157, 255, .08)); border: 1px solid light-dark(#D9E4FF, rgba(94, 157, 255, .22)); }
.sch-callout .sch-icon { flex: none; font-size: 1.15rem; color: var(--sch-accent); }
.sch-callout a { font-weight: 600; color: var(--sch-accent); }

/* ================================================================ Streamlit's own widgets */
/* Tabs as a segmented control: react-aria in Streamlit 1.6x, BaseWeb before */
.stApp [data-testid="stTabs"] [role="tablist"] { gap: .2rem; width: fit-content; max-width: 100%; padding: .28rem;
  border-radius: 12px; background: var(--sch-panel); border: 1px solid var(--sch-line); overflow-x: auto;
  scrollbar-width: none; }
.stApp [data-testid="stTab"], .stApp [data-testid="stTabs"] [data-baseweb="tab"] { height: auto; margin: 0;
  padding: .45rem .9rem; border-radius: 9px; transition: background-color .2s, box-shadow .2s; }
.stApp [data-testid="stTab"]:hover { background: light-dark(rgba(255, 255, 255, .75), rgba(255, 255, 255, .05)); }
.stApp [data-testid="stTab"][aria-selected="true"],
.stApp [data-testid="stTabs"] [data-baseweb="tab"][aria-selected="true"] { background: var(--sch-surface);
  box-shadow: 0 1px 3px light-dark(rgba(16, 24, 40, .1), rgba(0, 0, 0, .5)), 0 0 0 1px var(--sch-line); }
.stApp [data-testid="stTab"] p, .stApp [data-testid="stTabs"] [data-baseweb="tab"] p { font-size: .86rem;
  font-weight: 600; color: var(--sch-muted); }
.stApp [data-testid="stTab"][aria-selected="true"] p,
.stApp [data-testid="stTabs"] [data-baseweb="tab"][aria-selected="true"] p { color: var(--sch-heading); }
.stApp [data-testid="stTab"] [data-testid="stIconMaterial"] { color: var(--sch-faint); }
.stApp [data-testid="stTab"][aria-selected="true"] [data-testid="stIconMaterial"] { color: var(--sch-accent); }
.stApp [data-testid="stTab"] .react-aria-SelectionIndicator, .stApp [data-testid="stTabs"] [data-baseweb="tab-highlight"],
.stApp [data-testid="stTabs"] [data-baseweb="tab-border"] { display: none; }
/* Buttons: Dandelion calls to action with navy text, as on the Rochester brand site */
.stApp [data-testid="stBaseButton-primary"], .stApp [data-testid="stBaseButton-secondary"],
.stApp [data-testid="stBaseLinkButton-primary"], .stApp [data-testid="stBaseLinkButton-secondary"],
.stApp [data-testid="stBaseButton-primaryFormSubmit"], .stApp [data-testid="stBaseButton-secondaryFormSubmit"] {
  min-height: 2.5rem; font-weight: 600; box-shadow: var(--sch-shadow-sm);
  transition: transform .18s var(--sch-ease), box-shadow .25s var(--sch-ease), background-color .2s, border-color .2s,
  color .2s; }
.stApp [data-testid="stBaseButton-primary"]:not(:disabled):hover,
.stApp [data-testid="stBaseButton-secondary"]:not(:disabled):hover,
.stApp [data-testid="stBaseLinkButton-primary"]:hover, .stApp [data-testid="stBaseLinkButton-secondary"]:hover,
.stApp [data-testid="stBaseButton-primaryFormSubmit"]:not(:disabled):hover,
.stApp [data-testid="stBaseButton-secondaryFormSubmit"]:not(:disabled):hover {
  transform: translateY(-1px); box-shadow: var(--sch-shadow-md); }
.stApp [data-testid="stBaseButton-primary"]:not(:disabled), .stApp [data-testid="stBaseLinkButton-primary"],
.stApp [data-testid="stBaseButton-primaryFormSubmit"]:not(:disabled) {
  background-color: #FFD82B; border-color: #FFD82B; color: #001E5F; }
.stApp [data-testid="stBaseButton-primary"]:not(:disabled):hover, .stApp [data-testid="stBaseLinkButton-primary"]:hover,
.stApp [data-testid="stBaseButton-primaryFormSubmit"]:not(:disabled):hover {
  background-color: #FFC200; border-color: #FFC200; color: #001E5F; }
.stApp [data-testid="stBaseButton-primary"]:not(:disabled) *, .stApp [data-testid="stBaseLinkButton-primary"] *,
.stApp [data-testid="stBaseButton-primaryFormSubmit"]:not(:disabled) * { color: #001E5F; }
.stApp [data-testid="stBaseButton-secondary"], .stApp [data-testid="stBaseLinkButton-secondary"],
.stApp [data-testid="stBaseButton-secondaryFormSubmit"] { background-color: var(--sch-surface); }
/* Copilot's example questions, as suggestion cards */
.stApp [class*="st-key-example-"] button { justify-content: flex-start; align-items: flex-start; min-height: 4.4rem;
  padding: .85rem 1rem; text-align: left; border-radius: 12px; border-color: var(--sch-line); }
.stApp [class*="st-key-example-"] button:not(:disabled):hover { border-color: light-dark(#9DB4F0, #3D5A9E);
  background-color: light-dark(#F8FAFF, rgba(94, 157, 255, .06)); color: inherit; }
.stApp [class*="st-key-example-"] button p { text-align: left; font-size: .88rem; line-height: 1.4; }
.stApp [class*="st-key-example-"] button [data-testid="stIconMaterial"] { color: var(--sch-accent); }
.stApp [data-testid="stExpander"] details { border-radius: 12px; background: var(--sch-surface);
  box-shadow: var(--sch-shadow-sm); transition: border-color .2s; }
.stApp [data-testid="stExpander"] details:hover { border-color: var(--sch-line-strong); }
.stApp [data-testid="stExpander"] summary p { font-weight: 600; }
.stApp [data-testid="stMetric"] { padding: .8rem 1rem; border-radius: 12px; background: var(--sch-surface);
  border: 1px solid var(--sch-line); box-shadow: var(--sch-shadow-sm); }
.stApp [data-testid="stMetricValue"] { font-weight: 700; letter-spacing: -.03em; color: var(--sch-heading);
  font-variant-numeric: tabular-nums lining-nums; }
.stApp [data-testid="stMetricLabel"] p { font-size: .8rem; font-weight: 600; color: var(--sch-muted); }
/* Chat: the student's messages on the right in a tinted bubble, the AI's on the left */
.stApp [data-testid="stChatMessage"] { gap: .8rem; padding: .35rem 0; background: transparent;
  animation: sch-rise .4s var(--sch-ease) backwards; }
.stApp [data-testid="stChatMessageAvatarCustom"] { border-radius: 10px; background-color: #001E5F; }
.stApp [data-testid="stChatMessageAvatarCustom"] [data-testid="stIconMaterial"] { color: #FFD82B; }
.stApp [data-testid="stChatMessage"]:has([aria-label="Chat message from user"]) { flex-direction: row-reverse; }
.stApp [data-testid="stChatMessage"]:has([aria-label="Chat message from user"]) [data-testid="stChatMessageAvatarCustom"] {
  background-color: #FFD82B; }
.stApp [data-testid="stChatMessage"]:has([aria-label="Chat message from user"])
  [data-testid="stChatMessageAvatarCustom"] [data-testid="stIconMaterial"] { color: #001E5F; }
.stApp [data-testid="stChatMessage"]:has([aria-label="Chat message from user"]) [data-testid="stChatMessageContent"] {
  flex: 0 1 auto; max-width: min(46rem, 82%); margin-left: auto; padding: .65rem 1rem; border-radius: 16px 4px 16px 16px;
  background: light-dark(#EEF3FF, rgba(94, 157, 255, .14)); }
.stApp [data-testid="stChatMessage"]:has([aria-label="Chat message from user"]) [data-testid="stChatMessageContent"] p {
  margin-bottom: 0; }
.stApp [data-testid="stChatInput"] { border-radius: 14px; box-shadow: var(--sch-shadow-md); }
/* Chart text in the theme's text colors (Vega draws SVG; CSS outranks its fill attributes) */
.stApp [data-testid="stVegaLiteChart"] .role-axis-label text, .stApp [data-testid="stVegaLiteChart"] .role-legend-label text,
.stApp [data-testid="stVegaLiteChart"] .mark-text.role-mark text { fill: var(--sch-muted); }
.stApp [data-testid="stToast"] { border-radius: 12px; border: 1px solid var(--sch-line); box-shadow: var(--sch-shadow-md); }

.sch-foot { margin-top: 3rem; padding-top: 1.1rem; border-top: 1px solid var(--sch-line); font-size: .76rem;
  line-height: 1.55; color: var(--sch-faint); }

@media (max-width: 640px) {
  .stApp [data-testid="stMainBlockContainer"] { padding: 4.4rem 1rem 2rem; }
  .stApp header[data-testid="stHeader"] { background: light-dark(rgba(255, 255, 255, .86), rgba(11, 17, 32, .86));
    -webkit-backdrop-filter: blur(10px); backdrop-filter: blur(10px); border-bottom: 1px solid var(--sch-line); }
  .sch-top { margin: 0 -1rem; padding: 0 1rem 1rem; }
  .stApp:has(section[data-testid="stSidebar"][data-collapsed="true"]) .sch-top,
  .stApp:has(section[data-testid="stSidebar"][aria-expanded="false"]) .sch-top { padding-left: 1rem; }
  .stApp .sch-top h1 { font-size: 1.7rem; }
  .sch-hero { padding: 1.25rem; }
  .stApp .sch-hero h2 { font-size: 1.8rem; }
  .sch-hero .side { align-items: flex-start; }
  .sch-hero .side .cap { text-align: left; }
}
@media (prefers-reduced-motion: reduce) {
  .stApp *, .stApp *::before, .stApp *::after { animation: none !important; transition: none !important; }
}
</style>
"""


def esc(text) -> str:
    return html.escape(str(text if text is not None else ""))


def typeset(text) -> str:
    """Text for HTML with a typographer's punctuation: curly apostrophes and quotes, a real ellipsis, and visa and
    form names (H-1B, F-1, I-20) that never break at their hyphen."""
    text = str(text if text is not None else "")
    text = re.sub(r"(?<=\w)'", "\u2019", text)  # employers’, don’t
    text = re.sub(r"'(?=\w)", "\u2018", text)
    text = re.sub(r'"(?=\w)', "\u201c", text).replace('"', "\u201d")
    text = re.sub(r"\b([A-Z])-(?=\d)", "\\1\u2011", text)  # a non-breaking hyphen
    return html.escape(text.replace("...", "\u2026"), quote=False)


def icon(name: str, extra: str = "") -> str:
    """A Material Symbols icon (the font Streamlit already loads) for custom HTML."""
    return f'<span class="sch-icon {extra}" aria-hidden="true">{esc(name)}</span>'


@cache
def data_uri(path: Path) -> str:
    kind = "image/png" if path.suffix == ".png" else "image/jpeg"
    return f"data:{kind};base64,{base64.b64encode(path.read_bytes()).decode()}"


def tone_for(name: str) -> str:
    """The same tint for the same company everywhere."""
    return TONES[int(hashlib.md5(name.encode()).hexdigest(), 16) % len(TONES)]


def initials(name: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z0-9]+", name or "") if w.lower() not in ("the", "and", "of")]
    return "".join(w[0] for w in words[:2]).upper() or "?"


def avatar(name: str, order: int = 0) -> str:
    return (f'<span class="sch-av t-{tone_for(name)}" style="--i:{order}" title="{esc(name)}">'
            f'{esc(initials(name))}</span>')


def page_header(title: str, subtitle: str, status: str = "", tone: str = "green", status_icon: str = "") -> str:
    """The page's title bar. The status pill shows a pulsing dot, or an icon if one is given."""
    pill = ""
    if status:
        mark = (icon(status_icon, "spin" if status_icon == "sync" else "") if status_icon
                else '<i class="dot" aria-hidden="true"></i>')
        pill = f'<span class="sch-pill {tone}">{mark}{typeset(status)}</span>'
    return (f'<div class="sch-top"><div><h1>{typeset(title)}</h1><p>{typeset(subtitle)}</p></div>'
            f'<div class="right">{pill}</div></div>')


def hero_card(kicker: str, number: str, headline: str, details: list[tuple[str, str]], people: list[str] = (),
              more: int = 0, caption: str = "") -> str:
    """A wide summary card: a highlighted number, one line of context and, on the right, a row of avatars."""
    meta = "".join(f"<span>{icon(name)}{typeset(text)}</span>" for name, text in details)
    faces = "".join(avatar(person, i) for i, person in enumerate(people))
    if more:
        faces += f'<span class="sch-av more" style="--i:{len(people)}">+{more}</span>'
    side = (f'<div class="side"><div class="sch-avatars">{faces}</div><div class="cap">{typeset(caption)}</div></div>'
            if people else "")
    return (f'<section class="sch-hero"><div><div class="kick">{icon("bolt")}{typeset(kicker)}</div>'
            f'<h2><b>{esc(number)}</b> {typeset(headline)}</h2><div class="meta">{meta}</div></div>{side}</section>')


def kpis(items: list[tuple[str, str, str, str, str]], live: bool = False) -> str:
    """Stat tiles: (icon, tone, value, label, note). A live row is redrawn when its numbers change, so it doesn't
    animate in again."""
    tiles = "".join(
        f'<div class="sch-kpi" style="--i:{i}"><div class="ic t-{tone}">{icon(name)}</div>'
        f'<div class="v">{esc(value)}</div><div class="l">{typeset(text)}</div>'
        + (f'<div class="s">{typeset(note)}</div>' if note else "") + "</div>"
        for i, (name, tone, value, text, note) in enumerate(items))
    return f'<div class="sch-kpis n{len(items)}{" live" if live else ""}">{tiles}</div>'


def label(text: str, icon_name: str = "", sub: str = "") -> str:
    """A card's title, with an optional icon and a line under it."""
    mark = icon(icon_name) if icon_name else ""
    return (f'<div class="sch-label">{mark}{typeset(text)}</div>'
            + (f'<div class="sch-sub">{typeset(sub)}</div>' if sub else ""))


def callout(text: str, link_text: str = "", url: str = "", icon_name: str = "info") -> str:
    link = f' <a href="{esc(url)}" target="_blank">{esc(link_text)}</a>.' if link_text else ""
    return f'<div class="sch-callout">{icon(icon_name)}<div>{typeset(text)}{link}</div></div>'


def brief_header(title: str) -> str:
    return (f'<div class="sch-brief"><span class="tag">{icon("auto_awesome")}AI brief</span>'
            f'<h4>{typeset(title)}</h4></div>')


def sidebar(inbox: str, inbox_detail: str, connected: bool, employers: int, chat_model: str, fast_model: str,
            host: str) -> str:
    def items(rows: list[tuple[str, str]]) -> str:
        return '<ul class="sch-side-list">' + "".join(f"<li>{icon(name)}<span>{esc(text)}</span></li>"
                                                      for name, text in rows) + "</ul>"

    sources = [("work", f"{employers} employers’ job boards (Greenhouse, Lever, Ashby, Amazon), refreshed every 6 hours"),
               ("account_balance", "USCIS H-1B Employer Data Hub, FY2019–FY2022"),
               ("gavel", "Federal Register rules and notices"),
               ("newspaper", "Google News on OPT, CPT, H-1B and F-1 visas")]
    models = [("forum", f"{chat_model}: Career Copilot, visa brief"),
              ("bolt", f"{fast_model}: email router and interview prep, jobs brief, sponsorship check")]
    tone = "green" if connected else "amber"
    return (f'<div class="sch-side"><div class="sch-ws"><div class="ic t-{tone}">{icon("mail")}</div>'
            f'<div><div class="k">Tracker inbox</div><div class="v">{esc(inbox)}</div>'
            f'<div class="s">{esc(inbox_detail)}</div></div><i class="dot" aria-hidden="true"></i></div>'
            f'<details class="sch-about"><summary>{icon("database")}Data sources and AI</summary><div class="body">'
            f'<div class="lab">Data</div>{items(sources)}<div class="lab">Models · {esc(host)}</div>{items(models)}'
            f'</div></details>'
            + creator_card()
            + '<div class="sch-side-note">A CIS438 student project. Not affiliated with or endorsed by the University '
              'of Rochester or Simon Business School. The demo inbox and network are made up.</div></div>')


def creator_card() -> str:
    photo = ASSETS / "creator.jpg"
    if not photo.exists():
        return ""
    name, line, link = CREATOR["name"], CREATOR["line"], CREATOR["link"]
    who, what = (name, line) if name else ("CIS438 capstone", "Simon Business School")
    more = f'<a href="{esc(link)}" target="_blank">LinkedIn ↗</a>' if link else ""
    return (f'<div class="sch-creator"><img src="{data_uri(photo)}" alt="Photo of the app\'s creator">'
            f'<div><div class="k">Built by</div><div class="who">{esc(who)}</div>'
            f'<div class="what">{esc(what)}</div>{more}</div></div>')


def chip(text: str, tone: str = "", tip: str = "") -> str:
    hover = f' title="{esc(tip)}"' if tip else ""
    return f'<span class="sch-chip {tone}"{hover}>{esc(text)}</span>'


def known_chip(text: str, tip: str = "") -> str:
    """'You know 2 people at Stripe', naming them on hover."""
    if not text:
        return ""
    hover = f' title="{esc(tip)}"' if tip else ""
    return f'<span class="sch-chip net"{hover}>{icon("group")}{esc(text)}</span>'


def ago(when) -> str:
    """'3h ago', '2d ago' or 'Nov 4'."""
    import pandas as pd  # here, not at the top, so the title page doesn't wait for pandas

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
    from sponsorship import STATUSES, explain

    tip = explain(state, verdict, approvals, note) + (f" The posting says: “{quote}”" if quote else "")
    return chip(visa_label(state, approvals), STATUSES.get(state, ("", "gray"))[1], tip)


def visa_label(state: str, approvals: int) -> str:
    """sponsorship.label, loaded on first use (it brings in pandas and pydantic)."""
    from sponsorship import label

    return label(state, approvals)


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


# System fonts for charts: Vega sizes axis labels when it draws, and the theme's web font (DM Sans) may not have
# loaded yet, which clips labels once it swaps in.
CHART_FONT = "'Segoe UI', -apple-system, BlinkMacSystemFont, 'Helvetica Neue', Arial, sans-serif"


def show_chart(chart) -> None:
    """An Altair chart at full width, on old and new Streamlit versions. Marks take their colors from the
    theme's chartCategoricalColors, so they suit the light and the dark theme."""
    import streamlit as st
    chart = chart.configure(font=CHART_FONT).configure_view(stroke=None)
    st.altair_chart(chart, **(supported(st.altair_chart, width="stretch") or {"use_container_width": True}))


FOOTER = ('<div class="sch-foot">Simon Career Hub is a CIS438 student project, not an official University of '
          'Rochester or Simon Business School service. Jobs come from employers’ public job boards; H-1B records '
          'from USCIS; news from Google News and the Federal Register. Visa information is general, not legal '
          'advice: check with your international student office before acting.</div>')
